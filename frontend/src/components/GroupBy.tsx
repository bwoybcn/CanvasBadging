// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Grouping a list of badges by where they came from, by graduate attribute, by Liverpool
 * Hallmark or by Liverpool Advantage Award category. A badge with several attributes appears under each one; a badge with none goes in a
 * group of its own at the end. The choice is offered only when some badge has an attribute or a
 * hallmark.
 */
import { RadioInput, RadioInputGroup } from "@instructure/ui";

export type Grouping = "source" | "attribute" | "hallmark" | "award";

export interface Groupable {
  attribute_names?: string[];
  hallmark_names?: string[];
  award_category_names?: string[];
}

export const NO_ATTRIBUTE = "No graduate attribute";
export const NO_HALLMARK = "No Liverpool Hallmark";
export const NO_AWARD = "No Liverpool Advantage Award category";

const NAMES = {
  attribute: (i: Groupable) => i.attribute_names ?? [],
  hallmark: (i: Groupable) => i.hallmark_names ?? [],
  award: (i: Groupable) => i.award_category_names ?? [],
};
const NONE = { attribute: NO_ATTRIBUTE, hallmark: NO_HALLMARK, award: NO_AWARD };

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
    const names = NAMES[by](item);
    if (names.length === 0) add(NONE[by], item);
    for (const n of names) add(n, item);
  }
  const entries = [...groups.entries()];
  if (by === "source") return entries;
  const none = NONE[by];
  return [
    ...entries.filter(([k]) => k !== none).sort(([a], [b]) => a.localeCompare(b)),
    ...entries.filter(([k]) => k === none),
  ];
}

export function canGroup(items: Groupable[]): boolean {
  return items.some((i) => NAMES.attribute(i).length + NAMES.hallmark(i).length + NAMES.award(i).length > 0);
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
      <RadioInput value="award" label="Liverpool Advantage Award category" />
    </RadioInputGroup>
  );
}
