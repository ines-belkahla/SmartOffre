import { afterEach, describe, expect, it, vi } from "vitest";

import {
  confirmOfferDocument,
  generateOffer,
  getDocumentPdfBlob,
  reviewKnowledge,
  submitOfferDocument,
  uploadOfferDocument,
  overrideTicketAssignment,
  assignTicket,
} from "./api";

const documentResponse = {
  id: 9,
  version_number: 2,
  parent_id: 8,
  source: "engineer_upload",
  original_name: "offer.docx",
  docx_sha256: "a".repeat(64),
  docx_size_bytes: 100,
  pdf_sha256: "b".repeat(64),
  pdf_size_bytes: 200,
  scan_status: "clean",
  conversion_status: "ready",
  processing_error: null,
  candidate_structure: { client: "Acme" },
  confirmed_structure: {},
  confirmed_at: null,
  submitted_at: null,
  approved_at: null,
  reviewed_docx_available: false,
  annotations: [],
  created_at: "2026-08-10T12:00:00Z",
};

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe("document workflow API", () => {
  it("sends the selected offer type for generation", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ status: "clarification_needed", message: "Test", offer: null }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await generateOffer("Une demande client suffisamment detaillee", "technical");

    const request = fetchMock.mock.calls[0][1];
    expect(JSON.parse(String(request?.body))).toMatchObject({
      offer_type: "technical",
    });
  });

  it("uploads DOCX using multipart data and bearer authentication", async () => {
    sessionStorage.setItem("offer-workflow-token", "token");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(documentResponse), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const file = new File(["docx"], "offer.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });

    await uploadOfferDocument(3, file);

    const [, request] = fetchMock.mock.calls[0];
    expect(request?.method).toBe("POST");
    expect(request?.body).toBeInstanceOf(FormData);
    expect((request?.headers as Record<string, string>).Authorization).toBe("Bearer token");
  });

  it("confirms and submits the exact document version", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(JSON.stringify(documentResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await confirmOfferDocument(3, 9, { client: "Acme" });
    await submitOfferDocument(3, 9);

    expect(fetchMock.mock.calls[0][0]).toContain("/offers/3/documents/9/confirmation");
    expect(fetchMock.mock.calls[1][0]).toContain("/offers/3/documents/9/submit");
  });

  it("loads the protected PDF as a blob", async () => {
    sessionStorage.setItem("offer-workflow-token", "token");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("%PDF-1.7", {
        status: 200,
        headers: { "Content-Type": "application/pdf" },
      }),
    );

    const blob = await getDocumentPdfBlob(3, 9);

    expect(blob.type).toBe("application/pdf");
  });

  it("records historical evidence feedback", async () => {
    const response = {
      id: 4,
      legacy_document_id: "legacy-4",
      document_type: "demande",
      source_file_name: "request.pdf",
      client: "BTS",
      category: "demande_service",
      review_status: "confirmed",
      reviewed_at: "2026-08-12T10:00:00Z",
      imported_at: "2026-08-12T09:00:00Z",
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await reviewKnowledge(4, "confirmed", "Vérifié");

    expect(fetchMock.mock.calls[0][0]).toContain("/admin/knowledge/4/review");
    const request = fetchMock.mock.calls[0][1];
    expect(request?.method).toBe("PATCH");
    expect(JSON.parse(String(request?.body))).toEqual({
      status: "confirmed",
      reviewed_payload: null,
      feedback_note: "Vérifié",
    });
  });
});

describe("ticket workflow API", () => {
  it("sends automatic assignment without inventing an assignee", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } }),
    );

    await assignTicket(12, "skills_availability");

    expect(fetchMock.mock.calls[0][0]).toContain("/tickets/12/assignment");
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
      mode: "skills_availability",
      assignee_id: null,
    });
  });

  it("includes the mandatory admin override reason", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } }),
    );

    await overrideTicketAssignment(12, "manual", 7, "Compétence rare validée");

    expect(fetchMock.mock.calls[0][0]).toContain("/tickets/12/assignment/override");
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toMatchObject({
      assignee_id: 7,
      reason: "Compétence rare validée",
    });
  });
});
