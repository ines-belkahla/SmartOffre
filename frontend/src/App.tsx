import { lazy, Suspense, useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  archiveOffer,
  addReviewAnnotation,
  confirmOfferDocument,
  deleteOffer,
  downloadOfferPdf,
  downloadOfferDocumentPdf,
  downloadOfferDocument,
  downloadOfferWord,
  generateOffer,
  generateOfferFromPdf,
  getAdminStatistics,
  getAdminModelMetrics,
  getLatestAdminBenchmark,
  getCurrentUser,
  getOperationalProfile,
  getGenerationRun,
  getOffer,
  listIncidents,
  listAdminUsers,
  listKnowledge,
  listOffers,
  login,
  reportIncident,
  reviewKnowledge,
  retryDocumentConversion,
  reviewOffer,
  runAdminBenchmark,
  signup,
  reviseOffer,
  submitOfferDocument,
  updateIncident,
  updateOperationalProfile,
  uploadKnowledge,
  uploadOfferDocument,
  assignTicket,
  changeTicketStatus,
  listTicketCandidates,
  listTickets,
  overrideTicketAssignment,
  type AdminStatistics,
  type AdminUser,
  type BenchmarkResult,
  type TechnicalMetrics,
  type GenerationRun,
  type Incident,
  type IncidentStatus,
  type KnowledgeDocument,
  type OfferDetail,
  type OfferDocument,
  type OfferFilters,
  type OfferStatus,
  type OfferSummary,
  type Role,
  type RequestedOfferType,
  type User,
  type AssignmentMode,
  type Ticket,
  type TicketCandidate,
  type TicketStatus,
  type EngineerOperationalProfile,
} from "./api";

const PdfPreview = lazy(() => import("./PdfPreview"));

const TOKEN_KEY = "offer-workflow-token";
const ROLE_LABELS: Record<Role, string> = {
  engineer: "Ingénieur",
  director: "Directeur",
  admin: "Administrateur",
};
const STATUS_LABELS: Record<OfferStatus, string> = {
  draft: "Brouillon",
  submitted: "Soumise",
  changes_requested: "À modifier",
  rejected: "Refusée",
  approved: "Acceptée",
};

function displayTitle(value: string): string {
  return /^offre de services?$/i.test(value.trim())
    ? "Proposition commerciale"
    : value;
}

function Mark() {
  return (
    <span className="mark" aria-hidden="true">
      <span>S</span>
    </span>
  );
}

function inlineText(value: string): ReactNode[] {
  return value
    .split(/(\*\*[^*]+\*\*)/g)
    .filter(Boolean)
    .map((part, index) =>
      part.startsWith("**") && part.endsWith("**") ? (
        <strong key={index}>{part.slice(2, -2)}</strong>
      ) : (
        part
      ),
    );
}

function OfferContent({ content }: { content: string }) {
  const lines = content.split("\n");
  const elements: ReactNode[] = [];
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index].trim();
    if (!line) continue;
    if (
      line.startsWith("|") &&
      lines[index + 1]?.trim().match(/^\|?[\s|:-]+\|?$/)
    ) {
      const rows: string[][] = [];
      while (index < lines.length && lines[index].trim().startsWith("|")) {
        if (!lines[index].trim().match(/^\|?[\s|:-]+\|?$/)) {
          rows.push(
            lines[index]
              .trim()
              .replace(/^\||\|$/g, "")
              .split("|")
              .map((cell) => cell.trim()),
          );
        }
        index += 1;
      }
      index -= 1;
      elements.push(
        <div className="offer-table-wrap" key={`table-${index}`}>
          <table>
            <thead>
              <tr>
                {rows[0]?.map((cell, cellIndex) => (
                  <th key={cellIndex}>{inlineText(cell)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(1).map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) => (
                    <td key={cellIndex}>{inlineText(cell)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
    } else if (/^#{1,6}\s/.test(line)) {
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading?.[1].length === 4) {
        elements.push(<h3 key={index}>{inlineText(heading[2])}</h3>);
      } else if (heading && heading[1].length >= 5) {
        elements.push(<h4 key={index}>{inlineText(heading[2])}</h4>);
      } else if (heading) {
        elements.push(<h2 key={index}>{inlineText(heading[2])}</h2>);
      }
    } else if (/^\d+(?:\.\d+)*[.)-]\s+/.test(line)) {
      const match = line.match(/^(\d+(?:\.\d+)*[.)-])\s+(.+)$/);
      if (match)
        elements.push(
          <p className="offer-numbered-item" key={index}>
            <strong>{match[1]}</strong>
            <span>{inlineText(match[2])}</span>
          </p>,
        );
    } else if (line.startsWith("- ")) {
      elements.push(
        <p className="offer-list-item" key={index}>
          {inlineText(line.slice(2))}
        </p>,
      );
    } else {
      elements.push(<p key={index}>{inlineText(line)}</p>);
    }
  }
  return <div className="offer-content">{elements}</div>;
}

type InternalEffort = {
  designation?: string;
  jours_homme?: number;
  profile_code?: string;
  profile_explanation?: string;
  estimation_explanation?: string;
  reference_designation?: string | null;
};

type InternalTask = {
  task_id?: string;
  designation?: string;
  resultat_attendu?: string;
};

function InternalEstimationDetails({ structure }: { structure: Record<string, unknown> }) {
  const rows = Array.isArray(structure.effort_rows)
    ? (structure.effort_rows as InternalEffort[])
    : [];
  const decomposition = structure.task_decomposition as
    | { tasks?: InternalTask[] }
    | null
    | undefined;
  const tasks = Array.isArray(decomposition?.tasks) ? decomposition.tasks : [];
  const rationale = Array.isArray(structure.offer_type_rationale)
    ? structure.offer_type_rationale.map(String)
    : [];
  const resolvedType = structure.resolved_offer_type === "technical"
    ? "Technique"
    : structure.resolved_offer_type === "commercial"
      ? "Commerciale"
      : "Non déterminée";

  return (
    <details className="internal-estimation">
      <summary>Détails internes de l'estimation</summary>
      <p className="internal-only-note">
        Visibles dans l'application uniquement. Ces informations ne sont pas incluses dans l'offre PDF ou Word.
      </p>
      <div className="internal-decision">
        <strong>Type retenu : offre {resolvedType.toLowerCase()}</strong>
        {rationale.map((item) => <span key={item}>{item}</span>)}
      </div>
      {!!tasks.length && (
        <section>
          <h3>Décomposition des travaux</h3>
          {tasks.map((task, index) => (
            <article key={task.task_id ?? index}>
              <strong>{task.designation ?? `Tâche ${index + 1}`}</strong>
              {task.resultat_attendu && <p>Résultat attendu : {task.resultat_attendu}</p>}
            </article>
          ))}
        </section>
      )}
      <section>
        <h3>Profils et choix des J/H</h3>
        {rows.map((row, index) => (
          <article key={`${row.designation}-${index}`}>
            <header>
              <strong>{row.designation ?? `Estimation ${index + 1}`}</strong>
              <span>{row.jours_homme ?? "-"} J/H · {row.profile_code ?? "Non affecté"}</span>
            </header>
            {row.profile_explanation && <p>{row.profile_explanation}</p>}
            {row.estimation_explanation && <p>{row.estimation_explanation}</p>}
            {row.reference_designation && <small>Référence : {row.reference_designation}</small>}
          </article>
        ))}
      </section>
    </details>
  );
}

function stringFields(values: Record<string, unknown>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(values).map(([key, value]) => [key, String(value ?? "")]),
  );
}

function LoginScreen({
  onAuthenticated,
}: {
  onAuthenticated: (user: User) => void;
}) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirmation, setPasswordConfirmation] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const accounts: Array<{ role: Role; email: string }> = [
    { role: "engineer", email: "engineer@example.com" },
    { role: "director", email: "director@example.com" },
    { role: "admin", email: "admin@example.com" },
  ];

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      if (mode === "signup" && password !== passwordConfirmation) {
        throw new Error("Les mots de passe ne correspondent pas.");
      }
      const result =
        mode === "login"
          ? await login(email, password)
          : await signup(email, fullName, password);
      sessionStorage.setItem(TOKEN_KEY, result.access_token);
      onAuthenticated(result.user);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Connexion impossible.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-context">
        <div className="brand-lockup">
          <Mark />
          <span>SmartOffre</span>
        </div>
        <div className="context-copy">
          <p className="eyebrow">Processus commercial maîtrisé</p>
          <h1>De la demande client à l'offre validée.</h1>
          <p className="lede">
            Générez, révisez et gouvernez chaque proposition dans un espace
            traçable.
          </p>
        </div>
        <div className="process-line">
          <span>01 Générer</span>
          <span>02 Réviser</span>
          <span>03 Valider</span>
        </div>
      </section>
      <section className="login-panel">
        <form className="login-form" onSubmit={submit}>
          <div>
            <p className="eyebrow">Accès sécurisé</p>
            <h2>{mode === "login" ? "Ouvrir votre espace" : "Créer votre espace"}</h2>
            <p className="muted">
              {mode === "login"
                ? "Connectez-vous ou utilisez une identité locale de test."
                : "Les nouveaux comptes disposent d'un espace ingénieur."}
            </p>
          </div>
          {mode === "signup" && (
            <label>
              Nom complet
              <input
                type="text"
                autoComplete="name"
                minLength={2}
                maxLength={200}
                required
                value={fullName}
                onChange={(event) => setFullName(event.target.value)}
              />
            </label>
          )}
          <label>
            Adresse e-mail
            <input
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label>
            Mot de passe
            <input
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              minLength={mode === "signup" ? 8 : undefined}
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {mode === "signup" && (
            <label>
              Confirmer le mot de passe
              <input
                type="password"
                autoComplete="new-password"
                minLength={8}
                required
                value={passwordConfirmation}
                onChange={(event) => setPasswordConfirmation(event.target.value)}
              />
            </label>
          )}
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button className="primary-button" disabled={submitting}>
            {submitting
              ? mode === "login" ? "Connexion..." : "Création..."
              : mode === "login" ? "Entrer dans l'espace" : "Créer mon compte"}
            <span>→</span>
          </button>
          {mode === "login" && (
            <div className="test-accounts">
              <span>Accès de démonstration</span>
              <div>
                {accounts.map((account) => (
                  <button
                    type="button"
                    key={account.role}
                    aria-pressed={email === account.email}
                    className={email === account.email ? "selected" : ""}
                    onClick={() => setEmail(account.email)}
                  >
                    {ROLE_LABELS[account.role]}
                  </button>
                ))}
              </div>
            </div>
          )}
          <button
            className="auth-mode-button"
            type="button"
            onClick={() => {
              const nextMode = mode === "login" ? "signup" : "login";
              setMode(nextMode);
              setError("");
              setEmail(nextMode === "signup" ? "" : "");
              setPassword("");
              setPasswordConfirmation("");
            }}
          >
            {mode === "login"
              ? "Pas encore de compte ? S'inscrire"
              : "Déjà un compte ? Se connecter"}
          </button>
        </form>
      </section>
    </main>
  );
}

function Status({ value }: { value: OfferStatus }) {
  return (
    <span className={`status status-${value}`}>{STATUS_LABELS[value]}</span>
  );
}

function ErrorMessage({ value }: { value: string }) {
  return value ? (
    <p className="form-error" role="alert">
      {value}
    </p>
  ) : null;
}

function qualityPercent(value: number | null | undefined): string {
  if (value == null) return "Non disponible";
  return `${Math.round(value * 100)} %`;
}

function modificationPercent(value: number | null | undefined): string {
  return value == null
    ? "Non disponible"
    : `${Math.round(value * 100) / 100} %`;
}

function metricPercent(value: number | null, unavailable = "Aucun run instrumenté"): string {
  return value == null ? unavailable : `${(value * 100).toFixed(1)} %`;
}

function metricNumber(
  value: number | null,
  digits = 0,
  unavailable = "Aucun run instrumenté",
): string {
  return value == null
    ? unavailable
    : new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits }).format(value);
}

function EngineerAssistant({
  selectedId,
  onStartNew,
}: {
  selectedId: number | null;
  onStartNew: () => void;
}) {
  const [offer, setOffer] = useState<OfferDetail | null>(null);
  const [demand, setDemand] = useState("");
  const [instruction, setInstruction] = useState("");
  const [offerType, setOfferType] = useState<RequestedOfferType>("auto");
  const [sourceMode, setSourceMode] = useState<"text" | "pdf">("text");
  const [pdf, setPdf] = useState<File | null>(null);
  const [documentFile, setDocumentFile] = useState<File | null>(null);
  const [documentFields, setDocumentFields] = useState<Record<string, string>>({});
  const [documentPanelOpen, setDocumentPanelOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [generationFailure, setGenerationFailure] = useState("");
  const [generationClarification, setGenerationClarification] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [reportDescription, setReportDescription] = useState("");
  const [reportMessage, setReportMessage] = useState("");
  const [selectedRevisionId, setSelectedRevisionId] = useState<number | null>(
    null,
  );

  useEffect(() => {
    if (selectedId)
      getOffer(selectedId)
        .then((result) => {
          setOffer(result);
          setSelectedRevisionId(null);
          setDocumentPanelOpen(false);
        })
        .catch((reason: Error) => setError(reason.message));
  }, [selectedId]);

  async function create(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setGenerationFailure("");
    setGenerationClarification(false);
    try {
      const result =
        sourceMode === "pdf" && pdf
          ? await generateOfferFromPdf(
              pdf,
              offerType,
            )
          : await generateOffer(
              demand,
              offerType,
            );
      if (result.offer) {
        setOffer(result.offer);
        setSelectedRevisionId(null);
      }
      if (!result.offer || result.status === "failed") {
        setGenerationClarification(result.status === "clarification_needed");
        setGenerationFailure(result.message ?? "La génération n'a pas abouti.");
      }
    } catch (reason) {
      setGenerationClarification(false);
      setGenerationFailure(
        reason instanceof Error ? reason.message : "Génération impossible.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function revise(event: FormEvent) {
    event.preventDefault();
    if (!offer) return;
    setBusy(true);
    setError("");
    try {
      setOffer(await reviseOffer(offer.id, instruction));
      setSelectedRevisionId(null);
      setInstruction("");
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Modification impossible.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function sendForReview() {
    if (!offer) return;
    setBusy(true);
    setError("");
    try {
      const activeDocument = offer.documents.at(-1);
      if (activeDocument) {
        await submitOfferDocument(offer.id, activeDocument.id);
        setOffer(await getOffer(offer.id));
      } else {
        throw new Error("Une version DOCX prête est obligatoire.");
      }
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Soumission impossible.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function uploadDocumentVersion() {
    if (!offer || !documentFile) return;
    setBusy(true);
    setError("");
    try {
      const uploaded = await uploadOfferDocument(offer.id, documentFile);
      setDocumentFile(null);
      setDocumentFields(stringFields(uploaded.candidate_structure));
      setOffer(await getOffer(offer.id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Import DOCX impossible.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDocumentFields() {
    if (!offer) return;
    const activeDocument = offer.documents.at(-1);
    if (!activeDocument) return;
    setBusy(true);
    setError("");
    try {
      await confirmOfferDocument(offer.id, activeDocument.id, documentFields);
      setOffer(await getOffer(offer.id));
      setDocumentPanelOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Confirmation impossible.");
    } finally {
      setBusy(false);
    }
  }

  async function retryConversion() {
    if (!offer || !activeDocument) return;
    setBusy(true);
    setError("");
    try {
      await retryDocumentConversion(offer.id, activeDocument.id);
      setOffer(await getOffer(offer.id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Conversion impossible.");
    } finally {
      setBusy(false);
    }
  }

  async function downloadDocumentVersion(document: OfferDocument, reviewed = false) {
    if (!offer) return;
    setBusy(true);
    setError("");
    try {
      await downloadOfferDocument(offer.id, document, reviewed);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Téléchargement impossible.");
    } finally {
      setBusy(false);
    }
  }

  async function download(format: "pdf" | "word") {
    if (!offer) return;
    setBusy(true);
    setError("");
    try {
      const document = offer.documents.at(-1);
      await (document
        ? format === "pdf"
          ? downloadOfferDocumentPdf(offer.id, document)
          : downloadOfferDocument(offer.id, document)
        : format === "pdf"
          ? downloadOfferPdf(offer.id)
          : downloadOfferWord(offer.id));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Téléchargement impossible.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function sendReport(event: FormEvent) {
    event.preventDefault();
    if (!offer) return;
    setBusy(true);
    setError("");
    setReportMessage("");
    try {
      await reportIncident(offer.id, reportDescription);
      setReportDescription("");
      setReportOpen(false);
      setReportMessage("L'incident a été transmis à l'administration.");
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Signalement impossible.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function archive() {
    if (!offer) return;
    setBusy(true);
    setError("");
    try {
      await archiveOffer(offer.id);
      setOffer(await getOffer(offer.id));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Archivage impossible.",
      );
    } finally {
      setBusy(false);
    }
  }

  const editable =
    offer && ["draft", "changes_requested"].includes(offer.status);
  const selectedRevision = offer?.revisions.find(
    (revision) => revision.id === selectedRevisionId,
  );
  const displayedContent =
    selectedRevision?.content ?? offer?.current_content ?? "";
  const activeDocument = offer?.documents.at(-1);
  useEffect(() => {
    if (!activeDocument) {
      setDocumentFields({});
      return;
    }
    setDocumentFields(stringFields(
      Object.keys(activeDocument.confirmed_structure).length
        ? activeDocument.confirmed_structure
        : activeDocument.candidate_structure,
    ));
  }, [activeDocument?.id]);
  const documentSubmittable =
    Boolean(activeDocument) &&
    activeDocument?.conversion_status === "ready" &&
      ["clean", "not_required"].includes(activeDocument.scan_status) &&
      Boolean(activeDocument.confirmed_at);
  return (
    <div className="assistant-layout">
      <aside className="history-panel">
        <button
          type="button"
          className="history-new-offer"
          disabled={busy}
          onClick={onStartNew}
        >
          <span>+</span>
          <strong>Générer une offre</strong>
        </button>
        <h2>Historique</h2>
        {!offer ? (
          <p>Aucune version pour le moment.</p>
        ) : (
          <>
            {offer.revisions
              .slice()
              .reverse()
              .map((revision) => (
                <button
                  className={
                    selectedRevisionId === revision.id ||
                    (!selectedRevisionId &&
                      revision.id === offer.revisions.at(-1)?.id)
                      ? "active"
                      : ""
                  }
                  key={revision.id}
                  onClick={() => setSelectedRevisionId(revision.id)}
                >
                  <strong>Version {revision.revision_number}</strong>
                  <span>
                    {revision.origin === "generated"
                      ? "Génération initiale"
                      : "Modification ingénieur"}
                  </span>
                  <small>
                    {new Date(revision.created_at).toLocaleDateString("fr-FR")}
                  </small>
                </button>
              ))}
          </>
        )}
      </aside>
      <section className="assistant-main">
        <div className="conversation">
          {!offer && (
            <div className="assistant-intro">
              <Mark />
              <h2>Décrivez la demande du client</h2>
              <p>
                Collez le besoin, les systèmes concernés et les prestations
                attendues. L'assistant préparera un premier brouillon contrôlé.
              </p>
            </div>
          )}
          {offer && (
            <>
              <article className="message message-user">
                <span>Votre demande</span>
                {offer.source_file_name ? (
                  <div className="submitted-pdf">
                    <strong>PDF soumis</strong>
                    <small>{offer.source_file_name}</small>
                  </div>
                ) : (
                  <p>{offer.demand_text}</p>
                )}
              </article>
              {offer.reviews.map((review) => (
                <article className="message message-review" key={review.id}>
                  <span>Retour de {review.director_name}</span>
                  <strong>
                    {review.decision === "request_changes"
                      ? "Modifications demandées"
                      : review.decision === "approve"
                        ? "Offre acceptée"
                        : "Offre refusée"}
                  </strong>
                  {review.comment && <p>{review.comment}</p>}
                </article>
              ))}
              {!!offer.current_quality.warnings?.length &&
                !selectedRevision && (
                  <aside className="quality-comments">
                    <strong>Commentaires internes</strong>
                    <p>
                      Ces contrôles restent dans l'espace ingénieur et ne font
                      pas partie de l'offre.
                    </p>
                    {offer.current_quality.warnings.map((warning) => (
                      <span key={warning}>{warning}</span>
                    ))}
                  </aside>
                )}
              {!selectedRevision && (
                <InternalEstimationDetails structure={offer.current_structure} />
              )}
              <article className="offer-document">
                <header>
                  <span>
                    {selectedRevision
                      ? `Version ${selectedRevision.revision_number}`
                      : "Version actuelle"}
                  </span>
                  <div className="document-meta">
                    {!selectedRevision && <Status value={offer.status} />}
                    <div className="document-actions">
                      <button
                        className="document-action"
                        disabled={busy || Boolean(selectedRevision) || Boolean(activeDocument && activeDocument.conversion_status !== "ready")}
                        onClick={() => download("pdf")}
                      >
                        PDF
                      </button>
                      <button
                        className="document-action"
                        disabled={busy || Boolean(selectedRevision)}
                        onClick={() => download("word")}
                      >
                        Word
                      </button>
                      {!selectedRevision && (
                        <button
                          className="document-action"
                          disabled={busy}
                          onClick={() => setReportOpen(!reportOpen)}
                        >
                          Signaler
                        </button>
                      )}
                      {!selectedRevision &&
                        offer.status === "approved" &&
                        !offer.archived_at && (
                          <button
                            className="document-action"
                            disabled={busy}
                            onClick={archive}
                          >
                            Archiver
                          </button>
                        )}
                    </div>
                  </div>
                </header>
                <OfferContent content={displayedContent} />
              </article>
            </>
          )}
        </div>
        <ErrorMessage value={error} />
        {generationFailure && (
          <aside className="failure-panel" role="alert">
            <strong>
              {generationClarification
                ? "La génération demande une vérification"
                : "La génération a échoué"}
            </strong>
            <p>{generationFailure}</p>
            {offer ? (
              <button
                className="outline-button"
                type="button"
                onClick={() => setReportOpen(true)}
              >
                Signaler cet échec
              </button>
            ) : (
              <small>
                {generationClarification
                  ? "Aucune offre n'a été créée. La demande a été extraite, mais une règle technique a empêché la validation du brouillon. Vous pouvez réessayer sans modifier le PDF."
                  : "Aucune offre n'a été créée : cet échec ne peut pas être rattaché à un signalement d'offre. Vous pouvez corriger la demande et réessayer."}
              </small>
            )}
          </aside>
        )}
        {reportMessage && (
          <p className="success-message" role="status">
            {reportMessage}
          </p>
        )}
        {reportOpen && offer && (
          <form className="incident-report" onSubmit={sendReport}>
            <label htmlFor="incident-description">
              Décrire le problème rencontré
            </label>
            <textarea
              id="incident-description"
              value={reportDescription}
              onChange={(event) => setReportDescription(event.target.value)}
              minLength={5}
              required
            />
            <div>
              <button
                type="button"
                className="outline-button"
                onClick={() => setReportOpen(false)}
              >
                Annuler
              </button>
              <button
                className="primary-button"
                disabled={busy || !reportDescription.trim()}
              >
                Envoyer le signalement
              </button>
            </div>
          </form>
        )}
        {!offer ? (
          <form className="composer demand-composer" onSubmit={create}>
            <div className="source-tabs">
              <button
                type="button"
                className={sourceMode === "text" ? "active" : ""}
                onClick={() => setSourceMode("text")}
              >
                Saisir le besoin
              </button>
              <button
                type="button"
                className={sourceMode === "pdf" ? "active" : ""}
                onClick={() => setSourceMode("pdf")}
              >
                Importer un PDF
              </button>
            </div>
            {sourceMode === "text" ? (
              <textarea
                aria-label="Besoin du client"
                value={demand}
                onChange={(event) => setDemand(event.target.value)}
                minLength={20}
                placeholder="Ex. Le client souhaite intégrer une API sécurisée à son système bancaire..."
                required
              />
            ) : (
              <label className="pdf-drop">
                <strong>Demande client au format PDF</strong>
                <span>
                  {pdf?.name ?? "Sélectionnez un document (25 Mo maximum)"}
                </span>
                <input
                  type="file"
                  accept="application/pdf,.pdf"
                  onChange={(event) => setPdf(event.target.files?.[0] ?? null)}
                  required
                />
              </label>
            )}
            <div className="composer-actions">
              <select
                aria-label="Type de l'offre"
                value={offerType}
                onChange={(event) =>
                  setOfferType(event.target.value as RequestedOfferType)
                }
              >
                <option value="auto">Type automatique</option>
                <option value="commercial">Offre commerciale</option>
                <option value="technical">Offre technique</option>
              </select>
              <button
                className="primary-button"
                disabled={busy || (sourceMode === "pdf" && !pdf)}
              >
                {busy ? "Génération en cours..." : "Générer l'offre"}
                <span>→</span>
              </button>
            </div>
          </form>
        ) : editable ? (
          <div className="document-workflow">
            {documentPanelOpen && (
              <div className="document-modal" role="dialog" aria-modal="true" aria-label="Gestion du document Word">
                <div className="document-modal-panel">
                  <button
                    type="button"
                    className="pdf-modal-close document-modal-close"
                    onClick={() => setDocumentPanelOpen(false)}
                    aria-label="Fermer la gestion du document Word"
                  >
                    ×
                  </button>
                  <section className="document-version-panel">
              <header>
                <div>
                  <strong>Document Word soumis</strong>
                  <small>
                    {activeDocument
                      ? `Version ${activeDocument.version_number} · ${activeDocument.original_name}`
                      : "Aucune version documentaire"}
                  </small>
                </div>
                {activeDocument && (
                  <span className={`processing-state ${activeDocument.conversion_status}`}>
                    {activeDocument.conversion_status === "ready"
                      ? "PDF prêt"
                      : activeDocument.conversion_status === "failed"
                        ? "Conversion échouée"
                        : "Traitement"}
                  </span>
                )}
              </header>
              {activeDocument?.processing_error && (
                <p className="form-error">{activeDocument.processing_error}</p>
              )}
              {activeDocument?.conversion_status === "failed" && (
                <button
                  type="button"
                  className="outline-button"
                  disabled={busy}
                  onClick={retryConversion}
                >
                  Relancer la conversion PDF
                </button>
              )}
              {activeDocument?.reviewed_docx_available && (
                <button
                  type="button"
                  className="outline-button"
                  disabled={busy}
                  onClick={() => downloadDocumentVersion(activeDocument, true)}
                >
                  Télécharger la version commentée
                </button>
              )}
              <label className="docx-drop">
                <span>{documentFile?.name ?? "Sélectionner la nouvelle version DOCX"}</span>
                <input
                  type="file"
                  accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  onChange={(event) => setDocumentFile(event.target.files?.[0] ?? null)}
                />
              </label>
              <button
                type="button"
                className="outline-button"
                disabled={busy || !documentFile}
                onClick={uploadDocumentVersion}
              >
                Analyser et préparer le PDF
              </button>
              {activeDocument && !activeDocument.confirmed_at && (
                <div className="confirmation-fields">
                  <strong>Confirmer les données extraites</strong>
                  {!Object.keys(documentFields).length && (
                    <p>Aucun champ clé détecté. Confirmez que le document peut être soumis tel quel.</p>
                  )}
                  {Object.entries(documentFields).map(([key, value]) => (
                    <label key={key}>
                      {key}
                      <input
                        value={value}
                        onChange={(event) =>
                          setDocumentFields((current) => ({ ...current, [key]: event.target.value }))
                        }
                      />
                    </label>
                  ))}
                  <button
                    type="button"
                    className="primary-button"
                    disabled={busy}
                    onClick={confirmDocumentFields}
                  >
                    Confirmer cette version
                  </button>
                </div>
              )}
                  </section>
                </div>
              </div>
            )}
            <form className="composer" onSubmit={revise}>
            <textarea
              value={instruction}
              onChange={(event) => setInstruction(event.target.value)}
              placeholder="Demandez une modification : raccourcir l'introduction, ajuster le délai..."
              required
            />
            <div>
              <button
                type="button"
                className="outline-button document-manage-button"
                onClick={() => setDocumentPanelOpen(true)}
              >
                Gérer le document Word
              </button>
              <span className="composer-note">
                Vous pouvez modifier l'offre ou l'envoyer telle quelle.
              </span>
              <button className="outline-button" disabled={busy}>
                {busy ? "Modification..." : "Appliquer la modification"}
              </button>
              <button
                className="primary-button"
                type="button"
                disabled={busy || !documentSubmittable}
                onClick={sendForReview}
              >
                {offer.status === "changes_requested"
                  ? "Renvoyer sans modification"
                  : "Soumettre au directeur"}
                <span>→</span>
              </button>
            </div>
            </form>
          </div>
        ) : (
          <div className="locked-note">
            Cette offre est verrouillée pendant ou après la révision du
            directeur.
          </div>
        )}
      </section>
      {busy && (
        <div className="generation-overlay" role="status" aria-live="polite">
          <div className="generation-card">
            <span className="generation-spinner" />
            <h2>{offer ? "Mise à jour de l'offre" : "Génération en cours"}</h2>
            <p>
              Analyse de la demande, préparation des sections et contrôle du
              document.
            </p>
            <div className="generation-progress">
              <span />
            </div>
            <small>Cette opération peut prendre quelques instants.</small>
          </div>
        </div>
      )}
    </div>
  );
}

interface FilterValues {
  status: OfferStatus | "";
  engineer_id: string;
  director_id: string;
  date_from: string;
  date_to: string;
  client: string;
}

const EMPTY_FILTERS: FilterValues = {
  status: "",
  engineer_id: "",
  director_id: "",
  date_from: "",
  date_to: "",
  client: "",
};

function apiFilters(values: FilterValues): OfferFilters {
  return {
    ...values,
    engineer_id: values.engineer_id ? Number(values.engineer_id) : undefined,
    director_id: values.director_id ? Number(values.director_id) : undefined,
  };
}

function OfferFilterBar({
  values,
  onChange,
  onApply,
  busy,
}: {
  values: FilterValues;
  onChange: (values: FilterValues) => void;
  onApply: () => void;
  busy: boolean;
}) {
  const field = (name: keyof FilterValues, value: string) =>
    onChange({ ...values, [name]: value });
  return (
    <form
      className="filter-bar"
      onSubmit={(event) => {
        event.preventDefault();
        onApply();
      }}
    >
      <label>
        Statut
        <select
          value={values.status}
          onChange={(event) => field("status", event.target.value)}
        >
          <option value="">Tous</option>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        ID ingénieur
        <input
          type="number"
          min="1"
          value={values.engineer_id}
          onChange={(event) => field("engineer_id", event.target.value)}
        />
      </label>
      <label>
        ID directeur
        <input
          type="number"
          min="1"
          value={values.director_id}
          onChange={(event) => field("director_id", event.target.value)}
        />
      </label>
      <label>
        Du
        <input
          type="date"
          value={values.date_from}
          onChange={(event) => field("date_from", event.target.value)}
        />
      </label>
      <label>
        Au
        <input
          type="date"
          value={values.date_to}
          onChange={(event) => field("date_to", event.target.value)}
        />
      </label>
      <label>
        Client
        <input
          value={values.client}
          onChange={(event) => field("client", event.target.value)}
          placeholder="Nom du client"
        />
      </label>
      <button className="primary-button" disabled={busy}>
        {busy ? "Chargement..." : "Filtrer"}
      </button>
    </form>
  );
}

function OffersTable({
  onOpen,
  admin = false,
  selectedId = null,
}: {
  onOpen?: (id: number) => void;
  admin?: boolean;
  selectedId?: number | null;
}) {
  const [offers, setOffers] = useState<OfferSummary[]>([]);
  const [selected, setSelected] = useState<OfferDetail | null>(null);
  const [pdfOffer, setPdfOffer] = useState<OfferDetail | null>(null);
  const [filters, setFilters] = useState<FilterValues>(EMPTY_FILTERS);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const refresh = async () => {
    setLoading(true);
    setError("");
    try {
      setOffers(await listOffers(admin ? apiFilters(filters) : {}));
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    void refresh();
  }, []);
  useEffect(() => {
    if (admin && selectedId) void choose(selectedId);
  }, [selectedId]);
  async function choose(id: number) {
    if (onOpen) {
      onOpen(id);
      return;
    }
    setError("");
    try {
      setSelected(await getOffer(id));
    } catch (reason) {
      setError((reason as Error).message);
    }
  }
  async function openAdminPdf(id: number) {
    setError("");
    try {
      setPdfOffer(await getOffer(id));
    } catch (reason) {
      setError((reason as Error).message);
    }
  }
  async function remove(id: number, title: string) {
    if (!window.confirm(`Supprimer définitivement « ${title} » ?`)) return;
    setError("");
    try {
      await deleteOffer(id);
      await refresh();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Suppression impossible.",
      );
    }
  }
  const latestRevision = selected?.revisions.at(-1);
  const latestReview = selected?.reviews.at(-1);
  return (
    <section className="content-page">
      <header className="section-heading">
        <div>
          <p className="eyebrow">Portefeuille</p>
          <h1>{admin ? "Registre des offres" : "Mes offres"}</h1>
          <p>
            {admin
              ? "Consultez le cycle, la qualité et les décisions de chaque offre."
              : "Retrouvez vos propositions et leurs statuts."}
          </p>
        </div>
      </header>
      {admin && (
        <OfferFilterBar
          values={filters}
          onChange={setFilters}
          onApply={refresh}
          busy={loading}
        />
      )}
      <ErrorMessage value={error} />
      {loading ? (
        <p className="empty-inline" role="status">
          Chargement des offres...
        </p>
      ) : (
        <div className="data-table offers-table">
          <div className="table-row table-head">
            <span>Offre</span>
            <span>Statut</span>
            <span>Mise à jour</span>
            <span>Actions</span>
          </div>
          {offers.length ? (
            offers.map((offer) => (
              <div className="table-row" key={offer.id}>
                <button
                  className="offer-title-button"
                  onClick={() => choose(offer.id)}
                >
                  <strong>{displayTitle(offer.title)}</strong>
                  <small>{offer.client ?? offer.engineer_name}</small>
                </button>
                <Status value={offer.status} />
                <span>
                  {new Date(offer.updated_at).toLocaleDateString("fr-FR")}
                  {offer.archived_at && <small>Archivée</small>}
                </span>
                <span className="row-actions">
                  <button
                    onClick={() =>
                      admin ? openAdminPdf(offer.id) : downloadOfferPdf(offer.id)
                    }
                  >
                    PDF
                  </button>
                  {!admin && offer.status === "draft" && (
                    <button
                      className="delete-link"
                      onClick={() => remove(offer.id, offer.title)}
                    >
                      Supprimer
                    </button>
                  )}
                </span>
              </div>
            ))
          ) : (
            <div className="empty-inline">
              Aucune offre ne correspond aux critères.
            </div>
          )}
        </div>
      )}
      {admin && pdfOffer && (() => {
        const document = pdfOffer.documents
          .filter((item) => item.conversion_status === "ready")
          .at(-1);
        return (
          <div className="pdf-modal" role="dialog" aria-modal="true" aria-label="Aperçu PDF administrateur">
            <div className="pdf-modal-panel">
              <header>
                <div>
                  <strong>Offre #{pdfOffer.id} · {displayTitle(pdfOffer.title)}</strong>
                  <small>{document ? `Version documentaire ${document.version_number}` : "Version générée"}</small>
                </div>
                <button
                  type="button"
                  className="pdf-modal-close"
                  onClick={() => setPdfOffer(null)}
                  aria-label="Fermer l'aperçu PDF"
                >
                  ×
                </button>
              </header>
              <Suspense fallback={<p className="pdf-loading">Chargement du lecteur PDF...</p>}>
                <PdfPreview offerId={pdfOffer.id} documentId={document?.id} />
              </Suspense>
            </div>
          </div>
        );
      })()}
      {admin && selected && (
        <aside className="detail-panel">
          <header>
            <div>
              <p className="eyebrow">Offre #{selected.id}</p>
              <h2>{displayTitle(selected.title)}</h2>
            </div>
            <button
              aria-label="Fermer le détail"
              onClick={() => setSelected(null)}
            >
              ×
            </button>
          </header>
          <div className="detail-metrics">
            <span>
              Qualité
              <strong>
                {qualityPercent(selected.current_quality.compliance_rate)}
              </strong>
            </span>
            <span>
              Confiance
              <strong>{selected.confidence ?? "Non disponible"}</strong>
            </span>
            <span>
              Dernière modification
              <strong>
                {modificationPercent(latestRevision?.modification_percent)}
              </strong>
            </span>
          </div>
          <dl>
            <div>
              <dt>Ingénieur</dt>
              <dd>
                {selected.engineer_name} (#{selected.engineer_id})
              </dd>
            </div>
            <div>
              <dt>Client</dt>
              <dd>{selected.client ?? "Non renseigné"}</dd>
            </div>
            <div>
              <dt>Révision</dt>
              <dd>
                {latestRevision
                  ? `Version ${latestRevision.revision_number}`
                  : "Aucune"}
              </dd>
            </div>
            <div>
              <dt>Dernier avis</dt>
              <dd>
                {latestReview
                  ? `${latestReview.director_name} : ${latestReview.comment || "sans commentaire"}`
                  : "Aucun avis"}
              </dd>
            </div>
          </dl>
          <article className="offer-document">
            <OfferContent content={selected.current_content} />
          </article>
        </aside>
      )}
    </section>
  );
}

function DashboardPage({ role }: { role: Role }) {
  const [offers, setOffers] = useState<OfferSummary[]>([]);
  const [statistics, setStatistics] = useState<AdminStatistics | null>(null);
  const [technical, setTechnical] = useState<TechnicalMetrics | null>(null);
  const [benchmark, setBenchmark] = useState<BenchmarkResult | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [benchmarkBusy, setBenchmarkBusy] = useState(false);
  const [error, setError] = useState("");
  async function refresh() {
    setLoading(true);
    setError("");
    try {
      if (role === "admin") {
        const [activity, modelMetrics, latestBenchmark, projectUsers] = await Promise.all([
          getAdminStatistics(),
          getAdminModelMetrics(),
          getLatestAdminBenchmark(),
          listAdminUsers(),
        ]);
        setStatistics(activity);
        setTechnical(modelMetrics);
        setBenchmark(latestBenchmark);
        setUsers(projectUsers);
      } else setOffers(await listOffers());
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  async function launchBenchmark() {
    setBenchmarkBusy(true);
    setError("");
    try {
      setBenchmark(await runAdminBenchmark());
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBenchmarkBusy(false);
    }
  }
  const count = (status: OfferStatus) =>
    offers.filter((offer) => offer.status === status).length;
  const technicalAreas = technical
    ? [
        {
          title: "Benchmark retrieval",
          description: "Recherche de l'offre manuellement appariée après exclusion de la demande testée des candidats.",
          metrics: [
            ["Précision@3", metricPercent(benchmark?.retrieval_precision_at_3 ?? null, "Benchmark non exécuté"), "Part des trois résultats qui correspondent à l'offre attendue"],
            ["Rappel@3", metricPercent(benchmark?.retrieval_recall_at_3 ?? null, "Benchmark non exécuté"), "Part des offres attendues retrouvées parmi les trois premiers résultats"],
            ["F1@3", metricPercent(benchmark?.retrieval_f1_at_3 ?? null, "Benchmark non exécuté"), "Équilibre entre précision@3 et rappel@3"],
          ],
        },
        {
          title: "Ancrage et structure",
          description: "Vérifie que la sortie est supportée par la source et exploitable par l'application.",
          metrics: [
            ["Couverture exigences", metricPercent(benchmark?.requirement_coverage_rate ?? technical.requirement_coverage_rate), "Exigences extraites retrouvées dans les offres générées"],
            ["Schéma valide", metricPercent(benchmark?.schema_valid_output_rate ?? technical.schema_valid_output_rate), "Réponses structurées lisibles et conformes au modèle attendu"],
            ["Conformité offre", metricPercent(benchmark?.compliance_pass_rate ?? technical.compliance_pass_rate, "Aucune qualité stockée"), "Offres sans avertissement des règles métier existantes"],
          ],
        },
        {
          title: "Fiabilité et vitesse",
          description: "Mesure le service complet, y compris les appels supplémentaires nécessaires.",
          metrics: [
            ["Latence p95", (benchmark?.p95_end_to_end_latency_ms ?? technical.p95_end_to_end_latency_ms) == null ? "Aucune exécution" : `${((benchmark?.p95_end_to_end_latency_ms ?? technical.p95_end_to_end_latency_ms)! / 1000).toFixed(1)} s`, "95 % des documents terminent au plus dans ce délai"],
            ["Exécutions réussies", metricPercent(benchmark?.successful_completion_rate ?? technical.successful_completion_rate, "Aucune exécution"), "Part des cycles terminés sans échec"],
            ["Taux de retry", metricPercent(benchmark?.retry_rate ?? technical.retry_rate), "Part des appels répétés après une sortie structurée invalide"],
          ],
        },
        {
          title: "Efficacité des tokens",
          description: "Quantité de contexte lu et de texte produit par document.",
          metrics: [
            ["Tokens d'entrée / document", metricNumber(benchmark?.average_input_tokens_per_document ?? technical.average_input_tokens_per_document), "Taille moyenne envoyée aux modèles"],
            ["Tokens de sortie / document", metricNumber(benchmark?.average_output_tokens_per_document ?? technical.average_output_tokens_per_document), "Taille moyenne générée par les modèles"],
            ["Tokens de sortie / seconde", metricNumber(benchmark?.output_tokens_per_second ?? technical.output_tokens_per_second, 1), "Vitesse réelle de génération Ollama"],
          ],
        },
        {
          title: "Qualité de la recherche",
          description: "Indique si les précédents fournis au modèle sont réellement proches de la demande.",
          metrics: [
            ["Meilleure similarité", metricPercent(benchmark?.average_best_retrieval_similarity ?? technical.average_best_retrieval_similarity), "Score moyen du précédent le plus proche"],
            ["Couverture retrieval", metricPercent(benchmark?.retrieval_coverage_rate ?? technical.retrieval_coverage_rate), "Demandes ayant trouvé au moins un précédent au seuil de similarité 0,60"],
            ["Similarité sélectionnée", metricPercent(benchmark?.average_selected_retrieval_similarity ?? technical.average_selected_retrieval_similarity), "Proximité moyenne des précédents réellement injectés"],
          ],
        },
      ]
    : [];
  return (
    <section className="content-page dashboard-page">
      <header className="section-heading">
        <div>
          <p className="eyebrow">Vue d'ensemble</p>
          <h1>Tableau de bord</h1>
          <p>Suivi synthétique de l'activité accessible à votre rôle.</p>
        </div>
        {role === "admin" && (
          <button
            className="primary-button benchmark-button"
            type="button"
            disabled={benchmarkBusy || loading}
            onClick={() => void launchBenchmark()}
          >
            {benchmarkBusy ? "Benchmark en cours..." : "Lancer le benchmark IA"}
          </button>
        )}
      </header>
      <ErrorMessage value={error} />
      {loading ? (
        <p className="empty-inline" role="status">
          Chargement des indicateurs...
        </p>
      ) : role === "admin" ? (
        technical && statistics ? (
          <div className="technical-dashboard">
            <div className="metric-coverage" role="status">
              <strong>{technical.run_count} cycles analysés</strong>
              <span>{technical.instrumented_run_count} avec télémétrie Ollama</span>
              <span>
                {benchmark
                  ? `Dernier benchmark: ${benchmark.document_count} demandes, ${new Date(benchmark.finished_at).toLocaleString("fr-FR")}`
                  : "Aucun benchmark enregistré"}
              </span>
            </div>
            <section className="technical-area">
              <header>
                <h2>Activité</h2>
                <p>Contexte opérationnel des résultats techniques affichés.</p>
              </header>
              <div className="metric-grid admin-metrics">
                {[
                  ["Offres générées", statistics.generated, "Volume total du projet"],
                  ["Offres acceptées", statistics.approved, "Décisions positives"],
                  ["À modifier", statistics.changes_requested, "Retours nécessitant une correction"],
                ].map(([label, value, note]) => (
                  <article key={label}><span>{label}</span><strong>{value}</strong><small>{note}</small></article>
                ))}
              </div>
            </section>
            {technicalAreas.map((area) => (
              <section className="technical-area" key={area.title}>
                <header><h2>{area.title}</h2><p>{area.description}</p></header>
                <div className="metric-grid admin-metrics">
                  {area.metrics.map(([label, value, note]) => (
                    <article key={label}><span>{label}</span><strong>{value}</strong><small>{note}</small></article>
                  ))}
                </div>
              </section>
            ))}
            <section className="technical-area">
              <header>
                <h2>Utilisateurs du projet</h2>
                <p>Comptes disposant d'un accès au projet.</p>
              </header>
              {users.length ? (
                <div className="data-table users-table">
                  <div className="table-row table-head">
                    <span>Utilisateur</span>
                    <span>Rôle</span>
                    <span>Statut</span>
                    <span>Créé le</span>
                  </div>
                  {users.map((projectUser) => (
                    <div className="table-row" key={projectUser.id}>
                      <span>
                        {projectUser.full_name}
                        <small>{projectUser.email}</small>
                      </span>
                      <span>{ROLE_LABELS[projectUser.role]}</span>
                      <span>{projectUser.is_active ? "Actif" : "Inactif"}</span>
                      <span>{new Date(projectUser.created_at).toLocaleDateString("fr-FR")}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="empty-inline">Aucun utilisateur enregistré.</p>
              )}
            </section>
            {!benchmark && (
              <p className="metric-notice">Lancez le benchmark pour rejouer les trois demandes appariées sans créer d'offres de production. F1@3 évalue la recherche de l'offre attendue; les autres cartes mesurent les générations temporaires.</p>
            )}
            {benchmark && benchmark.error_count > 0 && (
              <p className="metric-notice">{benchmark.error_count} cas ont échoué pendant le dernier benchmark. Les taux de réussite et les détails techniques tiennent compte de ces échecs.</p>
            )}
          </div>
        ) : (
          <p className="empty-inline">Aucune statistique disponible.</p>
        )
      ) : (
        <div className="metric-grid">
          <article>
            <span>Offres visibles</span>
            <strong>{offers.length}</strong>
            <small>Périmètre {ROLE_LABELS[role].toLowerCase()}</small>
          </article>
          <article>
            <span>À examiner</span>
            <strong>{count("submitted")}</strong>
            <small>En attente de décision</small>
          </article>
          <article>
            <span>Acceptées</span>
            <strong>{count("approved")}</strong>
            <small>Cycle terminé</small>
          </article>
        </div>
      )}
    </section>
  );
}

function DirectorReview() {
  const [offers, setOffers] = useState<OfferSummary[]>([]);
  const [selected, setSelected] = useState<OfferDetail | null>(null);
  const [comment, setComment] = useState("");
  const [selectedText, setSelectedText] = useState("");
  const [annotationComment, setAnnotationComment] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = () =>
    listOffers()
      .then(setOffers)
      .catch((reason: Error) => setError(reason.message));
  useEffect(() => {
    void refresh();
  }, []);
  async function choose(id: number) {
    try {
      setSelected(await getOffer(id));
    } catch (reason) {
      setError((reason as Error).message);
    }
  }
  async function decide(decision: "approve" | "reject" | "request_changes") {
    if (!selected) return;
    setBusy(true);
    setError("");
    try {
      await reviewOffer(selected.id, decision, comment);
      setSelected(null);
      setComment("");
      await refresh();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function addComment() {
    const document = selected?.documents
      .filter((item) => item.submitted_at)
      .at(-1);
    if (!selected || !document || !annotationComment.trim()) return;
    setBusy(true);
    setError("");
    try {
      await addReviewAnnotation(
        selected.id,
        document.id,
        selectedText.trim(),
        annotationComment.trim(),
      );
      setSelected(await getOffer(selected.id));
      setSelectedText("");
      setAnnotationComment("");
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const submittedDocument = selected?.documents
    .filter((item) => item.submitted_at)
    .at(-1);
  return (
    <section className="review-layout">
      <div className="review-queue">
        <header>
          <p className="eyebrow">Direction</p>
          <h1>Offres à examiner</h1>
        </header>
        {offers.map((offer) => (
          <button
            key={offer.id}
            className={selected?.id === offer.id ? "selected" : ""}
            onClick={() => choose(offer.id)}
          >
            <strong>{displayTitle(offer.title)}</strong>
            <span>{offer.engineer_name}</span>
            <small>
              {new Date(offer.updated_at).toLocaleDateString("fr-FR")}
            </small>
          </button>
        ))}
        {!offers.length && (
          <p className="empty-inline">La file de révision est vide.</p>
        )}
      </div>
      <div className="review-detail">
        <ErrorMessage value={error} />
        {selected ? (
          <>
            <header className="section-heading">
              <div>
                <p className="eyebrow">Offre #{selected.id}</p>
                <h1>{displayTitle(selected.title)}</h1>
                <p>Préparée par {selected.engineer_name}</p>
              </div>
              <Status value={selected.status} />
            </header>
            <article className="demand-reference">
              <strong>Demande source</strong>
              <p>{selected.demand_text}</p>
            </article>
            {submittedDocument?.conversion_status === "ready" ? (
              <article className="offer-document pdf-document">
                <header>
                  <span>Version documentaire {submittedDocument.version_number}</span>
                  <small>SHA-256 {submittedDocument.docx_sha256.slice(0, 12)}…</small>
                </header>
                <Suspense fallback={<p className="pdf-loading">Chargement du lecteur PDF...</p>}>
                  <PdfPreview offerId={selected.id} documentId={submittedDocument.id} />
                </Suspense>
              </article>
            ) : (
              <article className="offer-document">
                <OfferContent content={selected.current_content} />
              </article>
            )}
            {submittedDocument && (
              <section className="review-annotations">
                <header>
                  <strong>Commentaires sur le document</strong>
                  <small>Ils seront aussi ajoutés à la copie Word retournée à l'ingénieur.</small>
                </header>
                {submittedDocument.annotations.map((annotation) => (
                  <article key={annotation.id}>
                    {annotation.selected_text && <blockquote>{annotation.selected_text}</blockquote>}
                    <p>{annotation.comment}</p>
                    <small>{annotation.director_name}</small>
                  </article>
                ))}
                <label>
                  Texte ou section concernée (facultatif)
                  <input
                    value={selectedText}
                    onChange={(event) => setSelectedText(event.target.value)}
                    placeholder="Copiez un court extrait du PDF"
                  />
                </label>
                <label>
                  Commentaire
                  <textarea
                    value={annotationComment}
                    onChange={(event) => setAnnotationComment(event.target.value)}
                  />
                </label>
                <button
                  className="outline-button"
                  disabled={busy || !annotationComment.trim()}
                  onClick={addComment}
                >
                  Ajouter le commentaire
                </button>
              </section>
            )}
            <div className="decision-box">
              <ErrorMessage value={error} />
              <label htmlFor="director-comment">
                Commentaire
                <textarea
                  id="director-comment"
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                  placeholder="Obligatoire pour un refus ou une demande de modification"
                />
              </label>
              <div>
                <button
                  className="outline-button"
                  disabled={busy || !comment.trim()}
                  onClick={() => decide("request_changes")}
                >
                  {busy ? "Décision en cours..." : "Demander des modifications"}
                </button>
                <button
                  className="danger-button"
                  disabled={busy || !comment.trim()}
                  onClick={() => decide("reject")}
                >
                  {busy ? "Décision en cours..." : "Refuser"}
                </button>
                <button
                  className="primary-button"
                  disabled={busy}
                  onClick={() => decide("approve")}
                >
                  {busy ? "Décision en cours..." : "Accepter"}
                </button>
              </div>
            </div>
          </>
        ) : (
          <div className="assistant-intro">
            <Mark />
            <h2>Sélectionnez une offre</h2>
            <p>La demande et l'offre seront affichées ici.</p>
          </div>
        )}
      </div>
    </section>
  );
}

function summaryField(
  source: Record<string, unknown> | null,
  ...keys: string[]
): unknown {
  return keys.map((key) => source?.[key]).find((value) => value != null);
}

function DetailValue({ value }: { value: unknown }) {
  if (Array.isArray(value))
    return value.length ? (
      <ul>
        {value.map((item, index) => (
          <li key={index}>
            {typeof item === "object" ? JSON.stringify(item) : String(item)}
          </li>
        ))}
      </ul>
    ) : (
      <span>Aucun</span>
    );
  if (value && typeof value === "object")
    return <pre>{JSON.stringify(value, null, 2)}</pre>;
  return (
    <span>
      {value == null || value === "" ? "Non disponible" : String(value)}
    </span>
  );
}

function GenerationRunPanel({
  id,
  onClose,
}: {
  id: number;
  onClose: () => void;
}) {
  const [run, setRun] = useState<GenerationRun | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setRun(null);
    setError("");
    getGenerationRun(id)
      .then(setRun)
      .catch((reason: Error) => setError(reason.message));
  }, [id]);
  const summary = run?.result_summary ?? null;
  const quality = run?.extraction_quality ?? null;
  return (
    <aside className="detail-panel run-panel">
      <header>
        <div>
          <p className="eyebrow">Exécution IA #{id}</p>
          <h2>Détail de génération</h2>
        </div>
        <button aria-label="Fermer le détail" onClick={onClose}>
          ×
        </button>
      </header>
      <ErrorMessage value={error} />
      {!run && !error ? (
        <p role="status">Chargement de l'exécution...</p>
      ) : (
        run && (
          <>
            <div className="detail-metrics">
              <span>
                Statut<strong>{run.status}</strong>
              </span>
              <span>
                Durée
                <strong>
                  {run.duration_ms == null
                    ? "Non disponible"
                    : `${(run.duration_ms / 1000).toFixed(1)} s`}
                </strong>
              </span>
              <span>
                Confiance / résultat
                <strong>
                  <DetailValue
                    value={summaryField(
                      summary,
                      "confidence",
                      "result",
                      "score",
                    )}
                  />
                </strong>
              </span>
            </div>
            <dl>
              <div>
                <dt>Systèmes préservés</dt>
                <dd>
                  <DetailValue
                    value={summaryField(
                      quality,
                      "systems_preserved",
                      "preserved_systems",
                    )}
                  />
                </dd>
              </div>
              <div>
                <dt>Exigences manquantes</dt>
                <dd>
                  <DetailValue
                    value={summaryField(
                      quality,
                      "missing_systems",
                      "missing_requirements",
                      "requirements_missing",
                    )}
                  />
                </dd>
              </div>
              <div>
                <dt>Avertissements</dt>
                <dd>
                  <DetailValue value={summaryField(quality, "warnings")} />
                </dd>
              </div>
              <div>
                <dt>Qualité d'extraction</dt>
                <dd>
                  <DetailValue value={run.extraction_quality} />
                </dd>
              </div>
              <div>
                <dt>Modèles</dt>
                <dd>
                  Texte : {run.text_model ?? "n/a"}
                  <br />
                  Vision : {run.vision_model ?? "n/a"}
                  <br />
                  Embeddings : {run.embedding_model ?? "n/a"}
                </dd>
              </div>
              <div>
                <dt>Prompt</dt>
                <dd>{run.prompt_version ?? "Non disponible"}</dd>
              </div>
              <div>
                <dt>Début / fin</dt>
                <dd>
                  {new Date(run.started_at).toLocaleString("fr-FR")}
                  <br />
                  {run.finished_at
                    ? new Date(run.finished_at).toLocaleString("fr-FR")
                    : "Non terminée"}
                </dd>
              </div>
            </dl>
            {run.error_message && (
              <div className="failure-panel">
                <strong>Détail de l'échec</strong>
                <p>{run.error_message}</p>
              </div>
            )}
          </>
        )
      )}
    </aside>
  );
}

function AdminIncidents({
  user,
  onOpenOffer,
}: {
  user: User;
  onOpenOffer: (id: number) => void;
}) {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [selected, setSelected] = useState<Incident | null>(null);
  const [status, setStatus] = useState<IncidentStatus | "">("");
  const [assignedFilter, setAssignedFilter] = useState("");
  const [assignedId, setAssignedId] = useState("");
  const [notes, setNotes] = useState("");
  const [runId, setRunId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  async function refresh() {
    setLoading(true);
    setError("");
    try {
      setIncidents(
        await listIncidents({
          status,
          assigned_admin_id: assignedFilter
            ? Number(assignedFilter)
            : undefined,
        }),
      );
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  function choose(incident: Incident) {
    setSelected(incident);
    setAssignedId(incident.assigned_admin_id?.toString() ?? "");
    setNotes(incident.admin_notes ?? "");
    setRunId(null);
  }
  async function save(nextStatus?: IncidentStatus) {
    if (!selected) return;
    setLoading(true);
    setError("");
    try {
      const updated = await updateIncident(selected.id, {
        assigned_admin_id: assignedId ? Number(assignedId) : null,
        admin_notes: notes,
        status: nextStatus,
      });
      setSelected(updated);
      setIncidents((items) =>
        items.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  }
  return (
    <section className="content-page">
      <header className="section-heading">
        <div>
          <p className="eyebrow">Supervision</p>
          <h1>Incidents</h1>
          <p>
            Qualifiez les signalements et accédez aux traces de génération
            associées.
          </p>
        </div>
      </header>
      <form
        className="filter-bar compact-filter"
        onSubmit={(event) => {
          event.preventDefault();
          void refresh();
        }}
      >
        <label>
          Statut
          <select
            value={status}
            onChange={(event) => setStatus(event.target.value as typeof status)}
          >
            <option value="">Tous</option>
            <option value="open">Ouvert</option>
            <option value="in_progress">En cours</option>
            <option value="resolved">Résolu</option>
          </select>
        </label>
        <label>
          ID administrateur
          <input
            type="number"
            min="1"
            value={assignedFilter}
            onChange={(event) => setAssignedFilter(event.target.value)}
          />
        </label>
        <button className="primary-button" disabled={loading}>
          Filtrer
        </button>
      </form>
      <ErrorMessage value={error} />
      {loading && !incidents.length ? (
        <p className="empty-inline" role="status">
          Chargement des incidents...
        </p>
      ) : (
        <div className="incident-layout">
          <div className="incident-list">
            {incidents.map((incident) => (
              <button
                key={incident.id}
                className={selected?.id === incident.id ? "selected" : ""}
                onClick={() => choose(incident)}
              >
                <strong>
                  Incident #{incident.id}
                  {incident.offer_id
                    ? ` · Offre #${incident.offer_id}`
                    : " · Génération sans offre"}
                </strong>
                <span>{incident.description}</span>
                <small>
                  {incident.status === "open"
                    ? "Ouvert"
                    : incident.status === "in_progress"
                      ? "En cours"
                      : "Résolu"}{" "}
                  · {new Date(incident.created_at).toLocaleDateString("fr-FR")}
                </small>
              </button>
            ))}
            {!incidents.length && (
              <p className="empty-inline">
                Aucun incident ne correspond aux critères.
              </p>
            )}
          </div>
          {selected ? (
            <aside className="incident-detail">
              <p className="eyebrow">Signalé par {selected.reporter_name}</p>
              <h2>Incident #{selected.id}</h2>
              <p>{selected.description}</p>
              <div className="row-actions">
                {selected.offer_id && (
                  <button onClick={() => onOpenOffer(selected.offer_id!)}>
                    Ouvrir l'offre
                  </button>
                )}
                {selected.generation_run_id && (
                  <button onClick={() => setRunId(selected.generation_run_id)}>
                    Exécution IA #{selected.generation_run_id}
                  </button>
                )}
              </div>
              <label>
                ID administrateur assigné
                <input
                  type="number"
                  min="1"
                  value={assignedId}
                  onChange={(event) => setAssignedId(event.target.value)}
                />
              </label>
              <button
                className="text-button"
                onClick={() => setAssignedId(String(user.id))}
              >
                M'assigner (#{user.id})
              </button>
              <label>
                Notes administratives
                <textarea
                  value={notes}
                  onChange={(event) => setNotes(event.target.value)}
                />
              </label>
              <div className="decision-actions">
                <button
                  className="outline-button"
                  disabled={loading}
                  onClick={() => save()}
                >
                  Enregistrer
                </button>
                {selected.status !== "in_progress" && (
                  <button
                    className="outline-button"
                    disabled={loading}
                    onClick={() => save("in_progress")}
                  >
                    Mettre en cours
                  </button>
                )}
                {selected.status !== "resolved" && (
                  <button
                    className="primary-button"
                    disabled={loading}
                    onClick={() => save("resolved")}
                  >
                    Résoudre
                  </button>
                )}
                {selected.status === "resolved" && (
                  <button
                    className="outline-button"
                    disabled={loading}
                    onClick={() => save("open")}
                  >
                    Rouvrir
                  </button>
                )}
              </div>
            </aside>
          ) : (
            <div className="empty-inline">Sélectionnez un incident.</div>
          )}
        </div>
      )}
      {runId && (
        <GenerationRunPanel id={runId} onClose={() => setRunId(null)} />
      )}
    </section>
  );
}

function AdminKnowledge() {
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [type, setType] = useState<"demande" | "offre">("offre");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const refresh = () =>
    listKnowledge()
      .then(setDocuments)
      .catch((reason: Error) => setMessage(reason.message));
  useEffect(() => {
    void refresh();
  }, []);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
    setMessage("");
    try {
      const document = await uploadKnowledge(file, type);
      setMessage(
        `${document.source_file_name} a été extrait et ajouté au corpus RAG.`,
      );
      setFile(null);
      await refresh();
    } catch (reason) {
      setMessage((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function decide(id: number, status: "confirmed" | "rejected") {
    setBusy(true);
    setMessage("");
    try {
      await reviewKnowledge(id, status);
      setMessage(status === "confirmed" ? "Document confirmé." : "Document rejeté.");
      await refresh();
    } catch (reason) {
      setMessage((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="content-page knowledge-page">
      <header className="section-heading">
        <div>
          <p className="eyebrow">Bibliothèque de référence</p>
          <h1>Corpus historique RAG</h1>
          <p>
            Ajoutez d'anciennes demandes et offres. Le PDF est extrait, audité,
            stocké en base et rendu disponible pour les prochaines générations.
          </p>
        </div>
      </header>
      <form className="upload-panel" onSubmit={submit}>
        <div>
          <span>01</span>
          <label>
            Type de document
            <select
              value={type}
              onChange={(event) => setType(event.target.value as typeof type)}
            >
              <option value="offre">Ancienne offre</option>
              <option value="demande">Ancienne demande</option>
            </select>
          </label>
        </div>
        <div>
          <span>02</span>
          <label>
            Fichier PDF
            <input
              type="file"
              accept="application/pdf,.pdf"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              required
            />
          </label>
        </div>
        <button className="primary-button" disabled={busy || !file}>
          {busy ? "Extraction en cours..." : "Extraire et enregistrer"}
          <span>→</span>
        </button>
      </form>
      {message && (
        <p
          role="status"
          className={
            message.includes("ajouté") ? "success-message" : "form-error"
          }
        >
          {message}
        </p>
      )}
      <div className="data-table knowledge-table">
        <div className="table-row table-head">
          <span>Document</span>
          <span>Type</span>
          <span>Client</span>
          <span>Validation</span>
          <span>Import</span>
        </div>
        {documents.map((document) => (
          <div className="table-row" key={document.id}>
            <strong>{document.source_file_name}</strong>
            <span>
              {document.document_type.replaceAll("_", " ")}
            </span>
            <span>{document.client ?? "Non identifié"}</span>
            <span>
              {document.review_status === "candidate" ? (
                <span className="table-actions">
                  <button disabled={busy} onClick={() => void decide(document.id, "confirmed")}>Confirmer</button>
                  <button disabled={busy} onClick={() => void decide(document.id, "rejected")}>Rejeter</button>
                </span>
              ) : document.review_status === "confirmed" ? "Confirmé" : "Rejeté"}
            </span>
            <span>
              {new Date(document.imported_at).toLocaleDateString("fr-FR")}
            </span>
          </div>
        ))}
      </div>
    </section>
  );
}

const TICKET_STATUS_LABELS: Record<TicketStatus, string> = {
  draft: "Brouillon",
  ready: "Prêt",
  assigned: "Assigné",
  in_progress: "En cours",
  blocked: "Bloqué",
  in_review: "En revue",
  completed: "Terminé",
  closed: "Clos",
  cancelled: "Annulé",
};

function deadlineLabel(value: string | null, now: number): string {
  if (!value) return "Échéance à définir";
  const milliseconds = new Date(value).getTime() - now;
  const days = Math.ceil(Math.abs(milliseconds) / 86_400_000);
  return milliseconds < 0 ? `En retard de ${days} j` : `${days} j restants`;
}

function ticketDisplayNumber(ticket: Ticket, tickets: Ticket[]): string {
  if (ticket.parent_id === null) return String(ticket.id);
  const position = tickets
    .filter((item) => item.parent_id === ticket.parent_id)
    .sort((left, right) => left.id - right.id)
    .findIndex((item) => item.id === ticket.id);
  return `${ticket.parent_id}.${position + 1}`;
}

function TicketDashboard({ user }: { user: User }) {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [selected, setSelected] = useState<Ticket | null>(null);
  const [candidates, setCandidates] = useState<TicketCandidate[]>([]);
  const [adminUsers, setAdminUsers] = useState<AdminUser[]>([]);
  const [mode, setMode] = useState<AssignmentMode>("skills_availability");
  const [assigneeId, setAssigneeId] = useState("");
  const [overrideReason, setOverrideReason] = useState("");
  const [now, setNow] = useState(Date.now());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function refresh() {
    setBusy(true);
    setError("");
    try {
      const result = await listTickets();
      setTickets(result);
      if (selected) setSelected(result.find((item) => item.id === selected.id) ?? null);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => { void refresh(); }, []);
  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(interval);
  }, []);
  useEffect(() => {
    if (user.role === "admin") void listAdminUsers().then(setAdminUsers).catch(() => undefined);
  }, [user.role]);

  async function choose(ticket: Ticket) {
    const assignmentMode = ticket.assignment_mode === "manual"
      ? "manual"
      : "skills_availability";
    setSelected(ticket);
    setMode(assignmentMode);
    setAssigneeId(ticket.assignee_id?.toString() ?? "");
    setOverrideReason("");
    setCandidates([]);
    if (ticket.parent_id && user.role !== "engineer") {
      try { setCandidates(await listTicketCandidates(ticket.id, assignmentMode)); }
      catch (reason) { setError((reason as Error).message); }
    }
  }
  async function distribute(override = false) {
    if (!selected) return;
    setBusy(true);
    setError("");
    try {
      if (override) {
        if (!assigneeId || !overrideReason.trim()) throw new Error("Sélectionnez un responsable et justifiez la dérogation.");
        await overrideTicketAssignment(selected.id, mode, Number(assigneeId), overrideReason);
      } else {
        await assignTicket(selected.id, mode, assigneeId ? Number(assigneeId) : undefined);
      }
      await refresh();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function move(status: TicketStatus) {
    if (!selected) return;
    setBusy(true);
    try {
      await changeTicketStatus(selected.id, status);
      await refresh();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const parents = tickets.filter((ticket) => ticket.parent_id === null);
  return (
    <section className="content-page ticket-page">
      <header className="section-heading">
        <div><p className="eyebrow">Exécution des offres</p><h1>Tickets</h1><p>Suivez les livrables, profils responsables et échéances depuis une vue partagée.</p></div>
      </header>
      <ErrorMessage value={error} />
      <div className="ticket-layout">
        <div className="ticket-tree">
          {parents.map((parent) => (
            <article key={parent.id} className="ticket-parent">
              <button onClick={() => void choose(parent)} className={selected?.id === parent.id ? "selected" : ""}>
                <span><strong>#{ticketDisplayNumber(parent, tickets)} {parent.title}</strong><small>Offre #{parent.offer_id} · {parent.estimated_person_days} J/H</small></span>
                <span className={`status-badge status-${parent.status}`}>{TICKET_STATUS_LABELS[parent.status]}</span>
                <span className="ticket-progress"><i style={{ width: `${parent.progress_percent}%` }} />{parent.progress_percent}%</span>
              </button>
              <div className="ticket-children">
                {tickets.filter((item) => item.parent_id === parent.id).map((ticket) => (
                  <button key={ticket.id} onClick={() => void choose(ticket)} className={selected?.id === ticket.id ? "selected" : ""}>
                    <span><strong>#{ticketDisplayNumber(ticket, tickets)} {ticket.title}</strong><small>{ticket.assignee_name ?? "Non assigné"} · {ticket.estimated_person_days} J/H</small></span>
                    <span className={`deadline ${ticket.due_at && new Date(ticket.due_at).getTime() < now ? "overdue" : ""}`}>{deadlineLabel(ticket.due_at, now)}</span>
                    <span className={`status-badge status-${ticket.status}`}>{TICKET_STATUS_LABELS[ticket.status]}</span>
                  </button>
                ))}
              </div>
            </article>
          ))}
          {!parents.length && !busy && <p className="empty-inline">Aucun ticket ne correspond aux filtres.</p>}
        </div>
        <aside className="ticket-detail">
          {!selected ? <p className="empty-inline">Sélectionnez un ticket.</p> : <>
            <p className="eyebrow">Ticket #{ticketDisplayNumber(selected, tickets)}</p><h2>{selected.title}</h2><p>{selected.description}</p>
            <dl><div><dt>Profil</dt><dd>{selected.required_profile ?? "Parent"}</dd></div><div><dt>Charge</dt><dd>{selected.estimated_person_days} J/H</dd></div><div><dt>Responsable</dt><dd>{selected.assignee_name ?? "À distribuer"}</dd></div><div><dt>Délai</dt><dd>{deadlineLabel(selected.due_at, now)}</dd></div>{selected.required_skills.length > 0 && <div><dt>Compétences requises</dt><dd>{selected.required_skills.join(", ")}</dd></div>}</dl>
            {selected.parent_id && (user.role === "director" || user.role === "admin") && <div className="assignment-panel">
              <h3>Distribution</h3>
              <label>Mode<select value={mode} onChange={(event) => { const next = event.target.value as AssignmentMode; setMode(next); setAssigneeId(""); void listTicketCandidates(selected.id, next).then(setCandidates).catch((reason: Error) => setError(reason.message)); }}><option value="skills_availability">Automatique</option><option value="manual">Manuelle</option></select></label>
              {mode !== "manual" && <div className="candidate-ranking"><small>Classement automatique</small>{candidates.map((candidate, index) => <span key={candidate.user_id}><strong>{index + 1}. {candidate.full_name}</strong><small>{candidate.workload.toFixed(1)} J/H de charge actuelle · {candidate.remaining_capacity.toFixed(1)} J/H disponibles</small></span>)}{!candidates.length && <p>Aucun profil compétent et disponible.</p>}</div>}
              {mode === "manual" && <label>Collaborateur<select value={assigneeId} onChange={(event) => setAssigneeId(event.target.value)}><option value="">Sélectionner</option>{candidates.map((candidate) => <option key={candidate.user_id} value={candidate.user_id}>{candidate.full_name} · {candidate.workload}/{candidate.capacity} J/H</option>)}</select></label>}
              <button className="primary-button" disabled={busy} onClick={() => void distribute(false)}>Distribuer</button>
              {user.role === "admin" && <><hr /><h3>Dérogation administrateur</h3><label>Collaborateur<select value={assigneeId} onChange={(event) => setAssigneeId(event.target.value)}><option value="">Sélectionner</option>{adminUsers.filter((item) => item.is_active).map((item) => <option key={item.id} value={item.id}>{item.full_name} · {item.role}</option>)}</select></label><label>Justification<textarea value={overrideReason} onChange={(event) => setOverrideReason(event.target.value)} /></label><button className="outline-button" disabled={busy || !overrideReason.trim()} onClick={() => void distribute(true)}>Forcer la distribution</button></>}
            </div>}
            {selected.parent_id && (user.role === "admin" || selected.assignee_id === user.id) && <div className="ticket-actions">{selected.status === "assigned" && <button onClick={() => void move("in_progress")}>Démarrer</button>}{selected.status === "in_progress" && <><button onClick={() => void move("blocked")}>Bloquer</button><button onClick={() => void move("in_review")}>Mettre en revue</button><button className="primary-button" onClick={() => void move("completed")}>Terminer</button></>}{selected.status === "blocked" && <button onClick={() => void move("in_progress")}>Reprendre</button>}{selected.status === "in_review" && <button onClick={() => void move("completed")}>Valider</button>}</div>}
          </>}
        </aside>
      </div>
    </section>
  );
}

function EngineerProfileSetup({
  onComplete,
  onSkip,
}: {
  onComplete: () => void;
  onSkip?: () => void;
}) {
  const [configuration, setConfiguration] = useState<EngineerOperationalProfile | null>(null);
  const [profileCode, setProfileCode] = useState("");
  const [selectedSkills, setSelectedSkills] = useState<string[]>([]);
  const [customSkill, setCustomSkill] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    getOperationalProfile()
      .then((result) => {
        setConfiguration(result);
        setProfileCode(result.profile_code ?? "");
        setSelectedSkills(result.skills.map((item) => item.code));
      })
      .catch((reason: Error) => setError(reason.message));
  }, []);
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!profileCode) return;
    setBusy(true);
    setError("");
    try {
      await updateOperationalProfile(profileCode, selectedSkills);
      onComplete();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function toggleSkill(code: string) {
    setSelectedSkills((current) =>
      current.includes(code) ? current.filter((item) => item !== code) : [...current, code],
    );
  }
  function addCustomSkill() {
    const value = customSkill.split(/\s+/).join(" ").trim();
    if (!value || selectedSkills.some((item) => item.toLocaleLowerCase() === value.toLocaleLowerCase())) return;
    setSelectedSkills((current) => [...current, value]);
    setCustomSkill("");
  }
  const controlledCodes = new Set(configuration?.skill_options.map((item) => item.code) ?? []);
  const skillOptions = [...(configuration?.skill_options ?? [])].sort((left, right) => {
    const leftSuggested = left.suggested_profiles.includes(profileCode) ? 0 : 1;
    const rightSuggested = right.suggested_profiles.includes(profileCode) ? 0 : 1;
    return leftSuggested - rightSuggested || left.name.localeCompare(right.name, "fr");
  });
  return (
    <main className="profile-setup-page">
      <section className="profile-setup-card">
        <header>
          <p className="eyebrow">Profil opérationnel</p>
          <h1>Comment intervenez-vous sur les projets ?</h1>
          <p>Choisissez le profil utilisé pour proposer et distribuer les tickets correspondant à votre activité.</p>
        </header>
        <form onSubmit={save}>
          <div className="profile-option-grid">
            {configuration?.options.map((option) => (
              <label key={option.code} className={profileCode === option.code ? "selected" : ""}>
                <input type="radio" name="operational-profile" value={option.code} checked={profileCode === option.code} onChange={() => setProfileCode(option.code)} />
                <span><strong>{option.name}</strong><small>{option.code}</small></span>
                <p>{option.description}</p>
                <small>{option.applicable_resource_categories.join(" · ")}</small>
              </label>
            ))}
          </div>
          <section className="skills-field">
            <div><strong>Vos compétences</strong><small>Les suggestions correspondant au profil choisi apparaissent en premier.</small></div>
            <div className="skill-option-grid">
              {skillOptions.map((skill) => (
                <label key={skill.code} className={`${selectedSkills.includes(skill.code) ? "selected" : ""} ${skill.suggested_profiles.includes(profileCode) ? "suggested" : ""}`}>
                  <input type="checkbox" checked={selectedSkills.includes(skill.code)} onChange={() => toggleSkill(skill.code)} />
                  <span>{skill.name}</span>
                  {skill.suggested_profiles.includes(profileCode) && <small>Suggérée</small>}
                </label>
              ))}
            </div>
            <div className="custom-skill-list">
              {selectedSkills.filter((code) => !controlledCodes.has(code)).map((skill) => (
                <button type="button" key={skill} onClick={() => toggleSkill(skill)}>{skill}<span aria-hidden="true">×</span></button>
              ))}
            </div>
            <div className="custom-skill-entry">
              <input value={customSkill} maxLength={80} placeholder="Compétence absente du catalogue" onChange={(event) => setCustomSkill(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addCustomSkill(); } }} />
              <button type="button" className="outline-button" onClick={addCustomSkill} disabled={!customSkill.trim()}>Ajouter</button>
            </div>
          </section>
          <ErrorMessage value={error} />
          <div className="profile-setup-actions">
            {onSkip && <button type="button" className="text-button" onClick={onSkip}>Configurer plus tard</button>}
            <button className="primary-button" disabled={busy || !configuration || !profileCode}>{busy ? "Enregistrement..." : "Enregistrer mon profil"}</button>
          </div>
        </form>
      </section>
    </main>
  );
}

type Page =
  | "assistant"
  | "dashboard"
  | "offers"
  | "reviews"
  | "profile"
  | "tickets"
  | "incidents"
  | "knowledge";
function Shell({
  user,
  onLogout,
  profileConfigured,
  onProfileConfigured,
}: {
  user: User;
  onLogout: () => void;
  profileConfigured: boolean | null;
  onProfileConfigured: () => void;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [selectedOffer, setSelectedOffer] = useState<number | null>(null);
  const [assistantEpoch, setAssistantEpoch] = useState(0);
  const [page, setPage] = useState<Page>(
    user.role === "engineer"
      ? "assistant"
      : user.role === "director"
        ? "reviews"
        : "dashboard",
  );
  const navigation: Record<
    Role,
    Array<{ page: Page; label: string; icon: string }>
  > = {
    engineer: [
      { page: "assistant", label: "Générer une offre", icon: "+" },
      { page: "dashboard", label: "Tableau de bord", icon: "◫" },
      { page: "offers", label: "Mes offres", icon: "≡" },
      { page: "tickets", label: "Tickets", icon: "#" },
      { page: "profile", label: "Mon profil", icon: "@" },
    ],
    director: [
      { page: "reviews", label: "À examiner", icon: "✓" },
      { page: "dashboard", label: "Tableau de bord", icon: "◫" },
      { page: "tickets", label: "Tickets", icon: "#" },
    ],
    admin: [
      { page: "dashboard", label: "Vue d'ensemble", icon: "◫" },
      { page: "offers", label: "Toutes les offres", icon: "≡" },
      { page: "tickets", label: "Tickets", icon: "#" },
      { page: "incidents", label: "Incidents", icon: "!" },
      { page: "knowledge", label: "Corpus RAG", icon: "+" },
    ],
  };
  function openOffer(id: number) {
    setSelectedOffer(id);
    setPage(user.role === "engineer" ? "assistant" : "offers");
  }
  function startNewOffer() {
    setSelectedOffer(null);
    setAssistantEpoch((value) => value + 1);
    setPage("assistant");
  }
  let content: ReactNode;
  if (page === "assistant")
    content = (
      <EngineerAssistant
        key={assistantEpoch}
        selectedId={selectedOffer}
        onStartNew={startNewOffer}
      />
    );
  else if (page === "reviews") content = <DirectorReview />;
  else if (page === "incidents")
    content = <AdminIncidents user={user} onOpenOffer={openOffer} />;
  else if (page === "knowledge") content = <AdminKnowledge />;
  else if (page === "tickets") content = <TicketDashboard user={user} />;
  else if (page === "profile") content = <EngineerProfileSetup onComplete={() => { onProfileConfigured(); setPage("assistant"); }} />;
  else if (page === "offers")
    content = (
      <OffersTable
        onOpen={user.role === "engineer" ? openOffer : undefined}
        admin={user.role === "admin"}
        selectedId={selectedOffer}
      />
    );
  else content = <DashboardPage role={user.role} />;
  const hasSidebar = user.role === "admin";
  return (
    <div
      className={`app-shell ${collapsed ? "sidebar-collapsed" : ""} ${!hasSidebar ? "director-shell" : ""}`}
    >
      {hasSidebar && (
        <aside className="sidebar">
          <nav aria-label="Navigation principale">
            <p>Espace</p>
            {navigation[user.role].map((item) => (
              <button
                type="button"
                key={item.page}
                aria-current={page === item.page ? "page" : undefined}
                className={page === item.page ? "active" : ""}
                title={item.label}
                onClick={() => setPage(item.page)}
              >
                <span className="nav-icon">{item.icon}</span>
                <span className="nav-label">{item.label}</span>
              </button>
            ))}
          </nav>
          <div className="sidebar-foot">
            <span className="connection-dot" />
            <span className="nav-label">API connectée</span>
            <small className="nav-label">Développement local</small>
          </div>
        </aside>
      )}
      <main className="workspace">
        <header className="workspace-header">
          {hasSidebar && (
            <button
              type="button"
              aria-label="Ouvrir le menu"
              className="mobile-menu"
              onClick={() => setCollapsed(!collapsed)}
            >
              ☰
            </button>
          )}
          <div className="header-brand">
            <Mark />
            <span>
              <strong>SmartOffre</strong>
              {user.role === "engineer" && <small>Assistant d'offre</small>}
            </span>
          </div>
          <div className="header-spacer" />
          {!hasSidebar && (
            <nav className="director-nav" aria-label="Navigation principale">
              {navigation[user.role].map((item) => (
                <button
                  type="button"
                  key={item.page}
                  aria-current={page === item.page ? "page" : undefined}
                  className={page === item.page ? "active" : ""}
                  onClick={() =>
                    item.page === "assistant"
                      ? startNewOffer()
                      : setPage(item.page)
                  }
                >
                  {item.label}
                </button>
              ))}
            </nav>
          )}
          <div className="user-summary">
            <span className="avatar">
              {user.full_name
                .split(" ")
                .map((word) => word[0])
                .join("")
                .slice(0, 2)}
            </span>
            <span>
              <strong>{user.full_name}</strong>
              <small>{ROLE_LABELS[user.role]}</small>
            </span>
            <button type="button" onClick={onLogout}>
              Se déconnecter
            </button>
          </div>
        </header>
        {user.role === "engineer" && profileConfigured === false && page !== "profile" && (
          <aside className="profile-reminder">
            <span><strong>Complétez votre profil opérationnel</strong><small>Ajoutez votre activité et vos compétences pour recevoir les tickets adaptés.</small></span>
            <button className="outline-button" onClick={() => setPage("profile")}>Configurer mon profil</button>
          </aside>
        )}
        {content}
      </main>
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [profileConfigured, setProfileConfigured] = useState<boolean | null>(null);
  useEffect(() => {
    const token = sessionStorage.getItem(TOKEN_KEY);
    if (!token) {
      setRestoring(false);
      return;
    }
    getCurrentUser(token)
      .then(setUser)
      .catch(() => sessionStorage.removeItem(TOKEN_KEY))
      .finally(() => setRestoring(false));
  }, []);
  useEffect(() => {
    if (!user || user.role !== "engineer") {
      setProfileConfigured(true);
      return;
    }
    setProfileConfigured(null);
    getOperationalProfile()
      .then((result) => setProfileConfigured(result.configured))
      .catch(() => setProfileConfigured(true));
  }, [user?.id, user?.role]);
  function logout() {
    sessionStorage.removeItem(TOKEN_KEY);
    setUser(null);
  }
  if (restoring)
    return (
      <div className="app-loading">
        <Mark />
        <span>Restauration de la session</span>
      </div>
    );
  return user ? (
    <Shell
      user={user}
      onLogout={logout}
      profileConfigured={profileConfigured}
      onProfileConfigured={() => setProfileConfigured(true)}
    />
  ) : (
    <LoginScreen onAuthenticated={setUser} />
  );
}
