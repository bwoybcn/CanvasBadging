// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Grouping a list of badges by where they came from, by graduate attribute or by Liverpool
 * Hallmark. A badge with several attributes appears under each one; a badge with none goes in a
 * group of its own at the end. The choice is offered only when some badge has an attribute or a
 * hallmark.
 */
import { RadioInput, RadioInputGroup } from "@instructure/ui";

export type Grouping = "source" | "attribute" | "hallmark";

export interface Groupable {
  attribute_names?: string[];
  hallmark_names?: string[];
}

export const NO_ATTRIBUTE = "No graduate attribute";
export const NO_HALLMARK = "No Liverpool Hallmark";

/** Groups in a stable order: first appearance for "source", alphabetical otherwise. */
export function groupItems<T extends Groupable>(
  items: T[],
  by: Grouping,
  source: (item: T) => string,
): [string, T[]][] {
  const groups = new Map<string, T[]>();
  const add = (k: string, item: T) => groups.set(k, [...(groups.get(k) ?? []), item]);
  for (const item of items) {
    if (by === "source") {
      add(source(item), item);
      continue;
    }
    const names = (by === "attribute" ? item.attribute_names : item.hallmark_names) ?? [];
    if (names.length === 0) add(by === "attribute" ? NO_ATTRIBUTE : NO_HALLMARK, item);
    for (const n of names) add(n, item);
  }
  const entries = [...groups.entries()];
  if (by === "source") return entries;
  const none = by === "attribute" ? NO_ATTRIBUTE : NO_HALLMARK;
  return [
    ...entries.filter(([k]) => k !== none).sort(([a], [b]) => a.localeCompare(b)),
    ...entries.filter(([k]) => k === none),
  ];
}

export function canGroup(items: Groupable[]): boolean {
  return items.some((i) => (i.attribute_names ?? []).length + (i.hallmark_names ?? []).length > 0);
}

export function GroupByChoice({
  value,
  onChange,
  sourceLabel,
}: {
  value: Grouping;
  onChange: (g: Grouping) => void;
  sourceLabel: string;
}) {
  return (
    <RadioInputGroup
      name="group-by"
      description="Group by"
      layout="columns"
      value={value}
      onChange={(_e, v) => onChange(v as Grouping)}
    >
      <RadioInput value="source" label={sourceLabel} />
      <RadioInput value="attribute" label="Graduate attribute" />
      <RadioInput value="hallmark" label="Liverpool Hallmark" />
    </RadioInputGroup>
  );
}
