import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Check,
  CircleAlert,
  Download,
  FileAudio,
  FileImage,
  FileText,
  LoaderCircle,
  Plus,
  Trash2,
  Upload,
  Wrench,
} from "lucide-react";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
const MAX_TEXT_BYTES = 1024 * 1024;

type InputMode = "text" | "audio" | "image" | "document";
type MaintenanceService = {
  description: string;
  action: string | null;
  system: string | null;
  parts_or_materials: string[];
  amount: string | null;
  evidence: string;
  evidence_page?: number | null;
  confidence: number | null;
};
type MaintenanceResult = {
  maintenance_date: string | null;
  vehicle: { model: string | null; year: number | null; license_plate: string | null } | null;
  services: MaintenanceService[];
  total_amount: string | null;
  currency: string | null;
  needs_review: boolean;
  review_reasons: string[];
};
type ExtractionResponse = {
  contract_version: string;
  run_id: string;
  trace_id: string;
  status: "completed";
  input_artifact_id: string | null;
  output_artifact_id: string | null;
  result: MaintenanceResult;
};
type OriginalInput =
  | { kind: "text"; text: string }
  | { kind: "audio" | "image" | "document"; filename: string; content_type: string; artifact_id: string };

async function errorMessage(response: Response): Promise<string> {
  const payload = await response.json().catch(() => null) as { detail?: unknown } | null;
  const detail = payload?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => item && typeof item === "object" && "msg" in item ? item.msg : null)
      .filter((message): message is string => typeof message === "string");
    if (messages.length) return messages.join(" ");
  }
  if (detail && typeof detail === "object" && "message" in detail) {
    const error = detail as { code?: unknown; message?: unknown };
    if (typeof error.message === "string") {
      return `${typeof error.code === "string" ? `${error.code}: ` : ""}${error.message}`;
    }
  }
  return `A API respondeu com HTTP ${response.status}.`;
}

function emptyService(evidence = ""): MaintenanceService {
  return {
    description: "",
    action: null,
    system: null,
    parts_or_materials: [],
    amount: null,
    evidence,
    evidence_page: null,
    confidence: null,
  };
}

export default function MaintenanceExtraction() {
  const [mode, setMode] = useState<InputMode>("text");
  const [sourceText, setSourceText] = useState("");
  const [sourceFile, setSourceFile] = useState<File | null>(null);
  const [language, setLanguage] = useState("pt");
  const [loading, setLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [error, setError] = useState("");
  const [run, setRun] = useState<ExtractionResponse | null>(null);
  const [result, setResult] = useState<MaintenanceResult | null>(null);
  const [originalInput, setOriginalInput] = useState<OriginalInput | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!sourceFile || mode === "text" || mode === "document") {
      setPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(sourceFile);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [mode, sourceFile]);

  function selectMode(nextMode: InputMode) {
    setMode(nextMode);
    setSourceFile(null);
    clearRun();
  }

  function clearRun() {
    setRun(null);
    setResult(null);
    setOriginalInput(null);
    setError("");
    setStatusMessage("");
  }

  async function extract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (loading) return;
    if (mode === "text" && !sourceText.trim()) {
      setError("Informe o texto que descreve a manutenção.");
      return;
    }
    if (mode !== "text") {
      if (!sourceFile) {
        setError("Selecione um arquivo para continuar.");
        return;
      }
      const isMarkdown = mode === "document" && sourceFile.name.toLowerCase().endsWith(".md");
      if (sourceFile.size > (isMarkdown ? MAX_TEXT_BYTES : MAX_UPLOAD_BYTES)) {
        setError(isMarkdown ? "O arquivo Markdown não pode exceder 1 MiB." : "O arquivo não pode exceder 25 MiB.");
        return;
      }
      if (mode === "document" && !isMarkdown && !sourceFile.name.toLowerCase().endsWith(".pdf")) {
        setError("Selecione um arquivo Markdown (.md) ou PDF.");
        return;
      }
      if (sourceFile.size === 0) {
        setError("O arquivo não pode estar vazio.");
        return;
      }
    }
    if (mode === "text" && new TextEncoder().encode(sourceText).byteLength > MAX_TEXT_BYTES) {
      setError("O texto não pode exceder 1 MiB.");
      return;
    }

    setLoading(true);
    setError("");
    setRun(null);
    setResult(null);
    setOriginalInput(null);
    try {
      let requestBody: { text: string } | { artifact_id: string; language?: string };
      let submittedInput: OriginalInput;
      if (mode === "text") {
        requestBody = { text: sourceText };
        submittedInput = { kind: "text", text: sourceText };
        setStatusMessage("Extraindo informações do texto…");
      } else {
        const file = sourceFile!;
        setStatusMessage("Armazenando arquivo original…");
        const formData = new FormData();
        formData.append("file", file);
        const upload = await fetch(`${API_URL}/v1/artifacts`, { method: "POST", body: formData });
        if (!upload.ok) throw new Error(await errorMessage(upload));
        const artifact = await upload.json() as { id: string };
        requestBody = {
          artifact_id: artifact.id,
          ...(mode === "audio" && language.trim() ? { language: language.trim() } : {}),
        };
        submittedInput = {
          kind: mode,
          filename: file.name,
          content_type: file.type || "application/octet-stream",
          artifact_id: artifact.id,
        };
        setStatusMessage("Processando arquivo e extraindo informações…");
      }

      const response = await fetch(`${API_URL}/v1/maintenance/extractions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const extraction = await response.json() as ExtractionResponse;
      setRun(extraction);
      setResult(structuredClone(extraction.result));
      setOriginalInput(submittedInput);
      setStatusMessage("");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Não foi possível extrair os dados.");
      setStatusMessage("");
    } finally {
      setLoading(false);
    }
  }

  function updateService<K extends keyof MaintenanceService>(
    index: number,
    key: K,
    value: MaintenanceService[K],
  ) {
    setResult((current) => current && ({
      ...current,
      services: current.services.map((service, serviceIndex) =>
        serviceIndex === index
          ? { ...service, [key]: value, ...(key === "evidence" ? { evidence_page: null } : {}) }
          : service,
      ),
    }));
  }

  function exportResult() {
    if (!run || !result || !originalInput) return;
    const content = {
      contract_version: run.contract_version,
      run_id: run.run_id,
      trace_id: run.trace_id,
      input_artifact_id: run.input_artifact_id,
      output_artifact_id: run.output_artifact_id,
      original_input: originalInput,
      result,
      human_reviewed: true,
    };
    const blob = new Blob([JSON.stringify(content, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `maintenance-extraction-${run.run_id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const accept = mode === "audio"
    ? "audio/wav,audio/x-wav,audio/mpeg,audio/ogg,audio/opus,.wav,.mp3,.ogg,.opus"
    : mode === "image"
      ? "image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp"
      : ".md,.pdf,text/markdown,application/pdf";

  return (
    <div className="maintenance-page">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">P4 · revisão humana</div>
          <h2>Extrair serviços de manutenção</h2>
        </div>
        <div className="run-count"><Wrench size={15} /> Texto · áudio · imagem · documentos</div>
      </div>
      <p className="muted maintenance-intro">
        Envie um relato, confira as evidências e corrija os campos antes de exportar o histórico.
      </p>

      <form className="maintenance-input" onSubmit={extract}>
        <div className="maintenance-modes" role="group" aria-label="Tipo de entrada">
          <button type="button" className={mode === "text" ? "active" : ""} onClick={() => selectMode("text")}>
            Texto
          </button>
          <button type="button" className={mode === "audio" ? "active" : ""} onClick={() => selectMode("audio")}>
            <FileAudio size={15} /> Áudio
          </button>
          <button type="button" className={mode === "image" ? "active" : ""} onClick={() => selectMode("image")}>
            <FileImage size={15} /> Imagem
          </button>
          <button type="button" className={mode === "document" ? "active" : ""} onClick={() => selectMode("document")}>
            <FileText size={15} /> Documento
          </button>
        </div>

        {mode === "text" ? (
          <div className="field-group">
            <label htmlFor="maintenance-source-text">Relato da manutenção</label>
            <textarea
              id="maintenance-source-text"
              value={sourceText}
              onChange={(event) => { setSourceText(event.target.value); clearRun(); }}
              maxLength={1_000_000}
              rows={7}
              placeholder="Ex.: Troquei o filtro de óleo do veículo. Custo total de R$ 650."
            />
            <small>{new TextEncoder().encode(sourceText).byteLength.toLocaleString()} / 1 MiB</small>
          </div>
        ) : (
          <div className="maintenance-file-area">
            <label className="file-picker maintenance-file-picker">
              {mode === "audio" ? <FileAudio size={17} /> : mode === "image" ? <FileImage size={17} /> : <FileText size={17} />}
              <span>{sourceFile?.name ?? (
                mode === "audio"
                  ? "Selecione áudio WAV, MP3, OGG ou Opus"
                  : mode === "image"
                    ? "Selecione imagem PNG, JPEG ou WebP"
                    : "Selecione documento Markdown ou PDF"
              )}</span>
              <input
                type="file"
                accept={accept}
                onChange={(event) => {
                  setSourceFile(event.target.files?.[0] ?? null);
                  clearRun();
                }}
              />
            </label>
            {sourceFile && (
              <small>
                {(sourceFile.size / 1024 / 1024).toFixed(2)} MiB · limite {
                  mode === "document" && sourceFile.name.toLowerCase().endsWith(".md") ? "1 MiB" : "25 MiB"
                }
              </small>
            )}
            {mode === "image" && previewUrl && <img className="maintenance-image-preview" src={previewUrl} alt="Prévia do documento selecionado" />}
            {mode === "audio" && previewUrl && <audio className="maintenance-audio-preview" controls src={previewUrl} />}
            {mode === "audio" && (
              <div className="maintenance-language field-group">
                <label htmlFor="maintenance-language">Idioma da transcrição (opcional)</label>
                <input id="maintenance-language" value={language} onChange={(event) => setLanguage(event.target.value)} maxLength={16} />
              </div>
            )}
          </div>
        )}

        {error && <div className="error-message" role="alert"><CircleAlert size={16} /> {error}</div>}
        {statusMessage && <div className="maintenance-status" role="status"><LoaderCircle className="spin" size={16} /> {statusMessage}</div>}
        <div className="maintenance-submit-row">
          <span>Arquivos originais são enviados ao armazenamento de artifacts antes da extração.</span>
          <button type="submit" className="composer-button" disabled={loading}>
            {loading ? <LoaderCircle className="spin" size={17} /> : <Upload size={17} />}
            {loading ? "Extraindo…" : "Extrair e revisar"}
          </button>
        </div>
      </form>

      {run && result && originalInput ? (
        <section className="maintenance-result" aria-label="Revisão do resultado">
          <div className="maintenance-result-heading">
            <div>
              <div className="eyebrow">Resultado estruturado</div>
              <h3>Revise antes de exportar</h3>
            </div>
            <button type="button" className="secondary-btn" onClick={exportResult}>
              <Download size={15} /> Exportar JSON revisado
            </button>
          </div>
          <div className="maintenance-identifiers">
            <span>Run <code>{run.run_id}</code></span>
            <span>Origem {originalInput.kind === "text" ? "texto" : originalInput.filename}</span>
          </div>

          {result.needs_review && (
            <div className="maintenance-review-alert">
              <AlertTriangle size={17} />
              <div><strong>Confirmação necessária</strong><span>O modelo encontrou informações ambíguas.</span></div>
            </div>
          )}

          <div className="maintenance-fields">
            <div className="field-group">
              <label htmlFor="maintenance-date">Data da manutenção</label>
              <input id="maintenance-date" type="date" value={result.maintenance_date ?? ""} onChange={(event) => setResult({ ...result, maintenance_date: event.target.value || null })} />
            </div>
            <div className="field-group">
              <label htmlFor="maintenance-total">Valor total</label>
              <input id="maintenance-total" inputMode="decimal" value={result.total_amount ?? ""} onChange={(event) => setResult({ ...result, total_amount: event.target.value || null })} />
            </div>
            <div className="field-group">
              <label htmlFor="maintenance-currency">Moeda</label>
              <input id="maintenance-currency" maxLength={3} value={result.currency ?? ""} onChange={(event) => setResult({ ...result, currency: event.target.value.toUpperCase() || null })} placeholder="BRL" />
            </div>
          </div>

          <fieldset className="maintenance-vehicle">
            <legend>Veículo (opcional)</legend>
            <div className="maintenance-fields">
              <div className="field-group">
                <label htmlFor="maintenance-model">Modelo</label>
                <input id="maintenance-model" value={result.vehicle?.model ?? ""} onChange={(event) => setResult({
                  ...result,
                  vehicle: { model: event.target.value || null, year: result.vehicle?.year ?? null, license_plate: result.vehicle?.license_plate ?? null },
                })} />
              </div>
              <div className="field-group">
                <label htmlFor="maintenance-year">Ano</label>
                <input id="maintenance-year" type="number" min="1886" value={result.vehicle?.year ?? ""} onChange={(event) => setResult({
                  ...result,
                  vehicle: { model: result.vehicle?.model ?? null, year: event.target.value ? Number(event.target.value) : null, license_plate: result.vehicle?.license_plate ?? null },
                })} />
              </div>
              <div className="field-group">
                <label htmlFor="maintenance-plate">Placa</label>
                <input id="maintenance-plate" value={result.vehicle?.license_plate ?? ""} onChange={(event) => setResult({
                  ...result,
                  vehicle: { model: result.vehicle?.model ?? null, year: result.vehicle?.year ?? null, license_plate: event.target.value || null },
                })} />
              </div>
            </div>
          </fieldset>

          <div className="maintenance-services-heading">
            <div><div className="eyebrow">Serviços extraídos</div><strong>{result.services.length} item(ns)</strong></div>
            <button type="button" className="secondary-btn" onClick={() => setResult({ ...result, services: [...result.services, emptyService(originalInput.kind === "text" ? originalInput.text : "")] })}>
              <Plus size={15} /> Adicionar serviço
            </button>
          </div>
          {result.services.length ? result.services.map((service, index) => (
            <article className="maintenance-service" key={`service-${index}`}>
              <div className="maintenance-service-heading">
                <strong>Serviço {index + 1}</strong>
                <button type="button" className="maintenance-remove" onClick={() => setResult({ ...result, services: result.services.filter((_, serviceIndex) => serviceIndex !== index) })} aria-label={`Remover serviço ${index + 1}`}>
                  <Trash2 size={15} />
                </button>
              </div>
              <div className="maintenance-fields">
                <div className="field-group">
                  <label htmlFor={`service-description-${index}`}>Descrição</label>
                  <input id={`service-description-${index}`} value={service.description} onChange={(event) => updateService(index, "description", event.target.value)} />
                </div>
                <div className="field-group">
                  <label htmlFor={`service-action-${index}`}>Ação</label>
                  <input id={`service-action-${index}`} value={service.action ?? ""} onChange={(event) => updateService(index, "action", event.target.value || null)} />
                </div>
                <div className="field-group">
                  <label htmlFor={`service-system-${index}`}>Sistema</label>
                  <input id={`service-system-${index}`} value={service.system ?? ""} onChange={(event) => updateService(index, "system", event.target.value || null)} />
                </div>
                <div className="field-group">
                  <label htmlFor={`service-amount-${index}`}>Valor do serviço</label>
                  <input id={`service-amount-${index}`} inputMode="decimal" value={service.amount ?? ""} onChange={(event) => updateService(index, "amount", event.target.value || null)} />
                </div>
              </div>
              <div className="maintenance-fields maintenance-fields--details">
                <div className="field-group">
                  <label htmlFor={`service-parts-${index}`}>Peças ou materiais (um por linha)</label>
                  <textarea id={`service-parts-${index}`} rows={2} value={service.parts_or_materials.join("\n")} onChange={(event) => updateService(index, "parts_or_materials", event.target.value.split("\n").map((item) => item.trim()).filter(Boolean))} />
                </div>
                <div className="field-group">
                  <label htmlFor={`service-evidence-${index}`}>Evidência do relato</label>
                  <textarea id={`service-evidence-${index}`} rows={2} value={service.evidence} onChange={(event) => updateService(index, "evidence", event.target.value)} />
                  {typeof service.evidence_page === "number" && <small>Evidência extraída da página {service.evidence_page} do PDF.</small>}
                </div>
              </div>
            </article>
          )) : <div className="inspector-empty">Nenhum serviço foi identificado. Você pode adicionar um item após revisar o relato.</div>}

          <div className="maintenance-review">
            <label className="toggle-row">
              <input type="checkbox" checked={result.needs_review} onChange={(event) => setResult({ ...result, needs_review: event.target.checked })} />
              <span>Este resultado ainda precisa de revisão</span>
            </label>
            <div className="field-group">
              <label htmlFor="maintenance-review-reasons">Observações de revisão (uma por linha)</label>
              <textarea id="maintenance-review-reasons" rows={3} value={result.review_reasons.join("\n")} onChange={(event) => setResult({
                ...result,
                review_reasons: event.target.value.split("\n").map((reason) => reason.trim()).filter(Boolean),
              })} />
            </div>
          </div>

          <details className="maintenance-original">
            <summary>Ver entrada original</summary>
            {originalInput.kind === "text" ? (
              <pre>{originalInput.text}</pre>
            ) : (
              <p>{originalInput.filename} · {originalInput.content_type} · artifact {originalInput.artifact_id}</p>
            )}
          </details>
          <div className="maintenance-export-note"><Check size={15} /> Correções ficam nesta tela e são incluídas no JSON exportado.</div>
        </section>
      ) : (
        !loading && <div className="inspector-empty maintenance-empty"><Wrench size={28} /><p>A extração estruturada, as evidências e as opções de revisão aparecerão aqui.</p></div>
      )}
    </div>
  );
}
