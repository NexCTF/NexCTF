import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { RejudgeBadge, RejudgeButton, RejudgeSwitch } from "@/components/rejudge-status";
import { getQuestionRejudge, startQuestionRejudge } from "@/lib/api";
import { renderWithQuery } from "@/test/render";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getQuestionRejudge: vi.fn(),
  startQuestionRejudge: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const idle = { pending: false, failed: false, done: null, total: null };

beforeEach(() => {
  vi.mocked(getQuestionRejudge).mockResolvedValue(idle);
});

it("shows the progress of a running re-judge", async () => {
  vi.mocked(getQuestionRejudge).mockResolvedValue({
    pending: true,
    failed: false,
    done: 120,
    total: 4000,
  });
  renderWithQuery(<RejudgeBadge questionId="q1" />);

  expect(await screen.findByText("Re-judging 120/4000")).toBeTruthy();
});

it("shows a queued re-judge without progress", async () => {
  vi.mocked(getQuestionRejudge).mockResolvedValue({
    pending: true,
    failed: false,
    done: null,
    total: null,
  });
  renderWithQuery(<RejudgeBadge questionId="q1" />);

  expect(await screen.findByText("Re-judging")).toBeTruthy();
});

it("flags a failed re-judge", async () => {
  vi.mocked(getQuestionRejudge).mockResolvedValue({ ...idle, failed: true });
  renderWithQuery(<RejudgeBadge questionId="q1" />);

  expect(await screen.findByText("Re-judge failed")).toBeTruthy();
});

it("shows nothing when no re-judge is pending", async () => {
  const { container } = renderWithQuery(<RejudgeBadge questionId="q1" />);

  await waitFor(() => expect(getQuestionRejudge).toHaveBeenCalledWith("q1"));
  expect(container.textContent).toBe("");
});

it("queues a re-judge and disables itself while it is pending", async () => {
  vi.mocked(startQuestionRejudge).mockResolvedValue({
    pending: true,
    failed: false,
    done: null,
    total: null,
  });
  renderWithQuery(<RejudgeButton questionId="q1" />);
  const button = await screen.findByRole("button", { name: "Re-judge now" });
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(false));

  await userEvent.click(button);

  expect(startQuestionRejudge).toHaveBeenCalledWith("q1");
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(true));
});

it("reports the switch's new state", async () => {
  const onChange = vi.fn();
  renderWithQuery(<RejudgeSwitch checked onCheckedChange={onChange} />);

  await userEvent.click(screen.getByRole("switch", { name: "Re-judge existing submissions" }));

  expect(onChange).toHaveBeenCalledWith(false, expect.anything());
});
