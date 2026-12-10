import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { type FilterOption, TableFilter } from "@/components/table-filter";

const TEAMS: FilterOption[] = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf"].map(
  (name) => ({ value: name, label: name }),
);

function setup(options: FilterOption[] = TEAMS, values: string[] = []) {
  const onChange = vi.fn();
  render(<TableFilter label="Team" options={options} values={values} onChange={onChange} />);
  return onChange;
}

describe("TableFilter", () => {
  it("commits the ticked values once, on close", async () => {
    const onChange = setup();
    await userEvent.click(screen.getByText("Team: All"));
    await userEvent.click(screen.getByRole("checkbox", { name: "Alpha" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Echo" }));
    expect(onChange).not.toHaveBeenCalled();

    await userEvent.keyboard("{Escape}");
    expect(onChange).toHaveBeenCalledExactlyOnceWith(["Alpha", "Echo"]);
  });

  it("does not commit when nothing changed", async () => {
    const onChange = setup(TEAMS, ["Alpha"]);
    await userEvent.click(screen.getByText("Team: Alpha"));
    await userEvent.keyboard("{Escape}");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("narrows long lists with a search box", async () => {
    setup();
    await userEvent.click(screen.getByText("Team: All"));
    await userEvent.type(screen.getByRole("textbox", { name: "Search options" }), "ch");

    expect(screen.getByRole("checkbox", { name: "Charlie" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Echo" })).toBeTruthy();
    expect(screen.queryByRole("checkbox", { name: "Alpha" })).toBeNull();
  });

  it("selects only the searched values with Select all", async () => {
    const onChange = setup();
    await userEvent.click(screen.getByText("Team: All"));
    await userEvent.type(screen.getByRole("textbox", { name: "Search options" }), "ch");
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.keyboard("{Escape}");
    expect(onChange).toHaveBeenCalledExactlyOnceWith(["Charlie", "Echo"]);
  });

  it("offers a search box even for short lists", async () => {
    setup(TEAMS.slice(0, 2));
    await userEvent.click(screen.getByText("Team: All"));
    expect(screen.getByRole("textbox", { name: "Search options" })).toBeTruthy();
  });

  it("clears the selection", async () => {
    const onChange = setup(TEAMS, ["Alpha", "Bravo"]);
    await userEvent.click(screen.getByText("Team: Alpha, Bravo"));
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    await userEvent.keyboard("{Escape}");
    expect(onChange).toHaveBeenCalledExactlyOnceWith([]);
  });

  it("treats every option ticked as no filter", async () => {
    const onChange = setup(TEAMS.slice(0, 3), ["Alpha"]);
    await userEvent.click(screen.getByText("Team: Alpha"));
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.keyboard("{Escape}");
    expect(onChange).toHaveBeenCalledExactlyOnceWith([]);
  });

  it("clears a committed filter at once with its X button", async () => {
    const onChange = setup(TEAMS, ["Alpha"]);
    await userEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith([]);
  });
});
