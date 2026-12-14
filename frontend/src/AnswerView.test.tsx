import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnswerView } from "./components/AnswerView";

vi.mock("./auth", () => ({ useAuth: () => ({ user: { is_admin: false } }) }));

describe("AnswerView", () => {
  it("shows the refusal state and never renders sources", () => {
    render(<AnswerView answer={{ refused: true, answer: "I don't know based on the available authorized documents.", citations: [] }} />);
    expect(screen.getByText(/I don't know based on the available authorized documents/)).toBeInTheDocument();
    expect(screen.queryByText("Sources")).not.toBeInTheDocument();
  });

  it("renders citations with document, page and quote", () => {
    render(
      <AnswerView
        answer={{
          refused: false,
          answer: "Roll back at 2% errors [C1]",
          citations: [{ citation_id: "C1", document_id: "d", document_title: "Runbook", page_number: 3, section_title: "Rollback", chunk_id: "c", quote: "error rate exceeds 2 percent", relevance_score: 0.9 }],
        }}
      />,
    );
    expect(screen.getByText("Runbook")).toBeInTheDocument();
    expect(screen.getByText("p. 3")).toBeInTheDocument();
    expect(screen.getByText("error rate exceeds 2 percent")).toBeInTheDocument();
  });

  it("hides the cache indicator from non-admins", () => {
    render(<AnswerView answer={{ refused: false, answer: "x", message_id: "m", retrieval_summary: { cache_hit: true, reranker: "none" } as never }} />);
    expect(screen.queryByText("cache hit")).not.toBeInTheDocument();
  });
});