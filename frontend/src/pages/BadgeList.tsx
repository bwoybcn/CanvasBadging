// SPDX-License-Identifier: AGPL-3.0-or-later
import { Button, Pill, Table, Text } from "@instructure/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";

import {
  apiFetch,
  POLICY_LABELS,
  STATE_LABELS,
  type DefinitionSummary,
} from "../api";
import { useAuth } from "../auth";
import { AppLink } from "../components/AppLink";
import { canGroup, GroupByChoice, type Grouping, groupItems } from "../components/GroupBy";
import { ErrorAlert, Loading, Page } from "../components/Page";
import { TableScroll } from "../components/TableScroll";

/** Badges that share a title get their course and last change shown, to tell them apart. */
const changed = (iso: string) =>
  new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

function BadgeTable({
  items,
  caption,
}: {
  items: DefinitionSummary[];
  caption: string;
}) {
  const counts = new Map<string, number>();
  for (const b of items) counts.set(b.title, (counts.get(b.title) ?? 0) + 1);
  return (
    <TableScroll>
      <Table caption={caption} margin="0 0 medium">
        <Table.Head>
          <Table.Row>
            <Table.ColHeader id="title">Badge</Table.ColHeader>
            <Table.ColHeader id="state">Status</Table.ColHeader>
            <Table.ColHeader id="category">Category</Table.ColHeader>
            <Table.ColHeader id="policy">Awarding</Table.ColHeader>
            <Table.ColHeader id="version">Version</Table.ColHeader>
            <Table.ColHeader id="changed">Last changed</Table.ColHeader>
          </Table.Row>
        </Table.Head>
        <Table.Body>
          {items.map((b) => (
            <Table.Row key={b.id}>
              <Table.RowHeader>
                <AppLink to={`/badges/${b.id}`}>
                  {b.title || "Untitled badge"}
                </AppLink>
                {(counts.get(b.title) ?? 0) > 1 && (
                  <Text as="div" size="small">
                    {`${STATE_LABELS[b.state]}${b.course_title ? `, ${b.course_title}` : ""}: another badge has the same title`}
                  </Text>
                )}
              </Table.RowHeader>
              <Table.Cell>
                <Pill>{STATE_LABELS[b.state]}</Pill>
              </Table.Cell>
              <Table.Cell>{b.category || "-"}</Table.Cell>
              <Table.Cell>
                {POLICY_LABELS[b.award_policy] ?? "Default"}
              </Table.Cell>
              <Table.Cell>{b.version_no}</Table.Cell>
              <Table.Cell>{changed(b.updated_at)}</Table.Cell>
            </Table.Row>
          ))}
        </Table.Body>
      </Table>
    </TableScroll>
  );
}

export function BadgeList() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [by, setBy] = useState<Grouping>("source");
  const q = useQuery({
    queryKey: ["achievements"],
    queryFn: () =>
      apiFetch<{ items: DefinitionSummary[] }>("/api/v1/achievements", token),
  });
  return (
    <Page
      title="Badges"
      actions={
        <Button color="primary" onClick={() => navigate("/badges/new")}>
          Create a badge
        </Button>
      }
    >
      {q.isPending && <Loading what="badges" />}
      {q.isError && <ErrorAlert error={q.error} />}
      {q.data && q.data.items.length === 0 && (
        <Text as="p">No badges yet. Create one to get started.</Text>
      )}
      {q.data && q.data.items.length > 0 && canGroup(q.data.items) && (
        <GroupByChoice value={by} onChange={setBy} sourceLabel="No grouping" />
      )}
      {q.data &&
        q.data.items.length > 0 &&
        groupItems(q.data.items, by, () => "Badges in your courses").map(([group, items]) => (
          <BadgeTable key={group} items={items} caption={group} />
        ))}
    </Page>
  );
}

export function ReviewQueue() {
  const { token } = useAuth();
  const q = useQuery({
    queryKey: ["achievements", "review"],
    queryFn: () =>
      apiFetch<{ items: DefinitionSummary[] }>(
        "/api/v1/achievements?review_queue=true",
        token,
      ),
  });
  return (
    <Page title="Review queue">
      {q.isPending && <Loading what="review queue" />}
      {q.isError && <ErrorAlert error={q.error} />}
      {q.data && q.data.items.length === 0 && (
        <Text as="p">Nothing is waiting for your review.</Text>
      )}
      {q.data && q.data.items.length > 0 && (
        <BadgeTable items={q.data.items} caption="Badges waiting for review" />
      )}
    </Page>
  );
}
