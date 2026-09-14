import { useEffect, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

import { getDocumentPdfBlob, getOfferPdfBlob } from "./api";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

export default function PdfPreview({
  offerId,
  documentId,
}: {
  offerId: number;
  documentId?: number;
}) {
  const [url, setUrl] = useState("");
  const [pages, setPages] = useState(0);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");

  useEffect(() => {
    let objectUrl = "";
    let cancelled = false;
    setUrl("");
    setError("");
    setPage(1);
    void (documentId
      ? getDocumentPdfBlob(offerId, documentId)
      : getOfferPdfBlob(offerId))
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((reason: Error) => setError(reason.message));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [offerId, documentId]);

  if (error) return <p className="form-error">{error}</p>;
  if (!url) return <p className="pdf-loading">Chargement de l'aperçu PDF...</p>;
  return (
    <div className="pdf-preview">
      <Document
        file={url}
        onLoadSuccess={({ numPages }) => setPages(numPages)}
        onLoadError={(reason) => setError(reason.message)}
      >
        <Page pageNumber={page} width={820} />
      </Document>
      {pages > 1 && (
        <nav aria-label="Navigation dans le document">
          <button disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>Précédente</button>
          <span>Page {page} sur {pages}</span>
          <button disabled={page >= pages} onClick={() => setPage((value) => value + 1)}>Suivante</button>
        </nav>
      )}
    </div>
  );
}
