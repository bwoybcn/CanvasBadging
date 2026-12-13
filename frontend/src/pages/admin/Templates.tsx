// SPDX-License-Identifier: AGPL-3.0-or-later
/** Institutional badge templates (spec §10.4). */
import { Button, Heading, NumberInput, SimpleSelect, Text, TextArea, TextInput, View } from "@instructure/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  apiFetch,
  apiSend,
  type BadgeTemplate,
  type GraduateAttribute,
  type OrgUnit,
  type TemplatePack,
} from "../../api";
import { useAuth } from "../../auth";
import { ColourField, LimitedTextArea } from "../../components/Fields";
import { ErrorAlert, Loading, roleFlags, useMe } from "../../components/Page";
import { AdminPage } from "./AdminPage";

const EMPTY = {
  name: "",
  description: "",
  org_unit_id: "",
  title: "",
  short_description: "",
  criteria_narrative: "",
  evidence_description: "",
  validity_days: "",
  skills: "",
  category: "",
  artwork_template: "shield",
  primary_colour: "",
  artwork_guidance: "",
};

/** Plain names for the draft fields a template fills in. */
export const FIELD_NAMES: Record<string, string> = {
  title: "title",
  short_description: "short description",
  description: "description",
  learning_outcomes: "learning outcomes",
  criteria_narrative: "criteria",
  category: "category",
  achievement_type: "type of achievement",
  demonstration_kind: "how it is demonstrated",
  evidence_description: "evidence",
  validity_days: "validity period",
  skills: "skills",
  graduate_attributes: "graduate attributes",
  hallmarks: "Liverpool Hallmarks",
  award_categories: "Liverpool Advantage Award categories",
  asset_id: "artwork",
  award_policy: "how it is awarded",
  artwork: "artwork conventions",
};

export function prefills(defaults: Record<string, unknown>): string {
  const names = Object.keys(defaults).map((k) => FIELD_NAMES[k] ?? k.replace(/_/g, " "));
  return names.length ? names.join(", ") : "nothing yet";
}

export function Templates() {
  const { token } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["admin-templates"],
    queryFn: () => apiFetch<BadgeTemplate[]>("/api/v1/admin/templates?include_archived=true", token),
  });
  const units = useQuery({ queryKey: ["org-units"], queryFn: () => apiFetch<OrgUnit[]>("/api/v1/admin/org-units", token) });
  const [v, setV] = useState(EMPTY);
  const set = (k: keyof typeof EMPTY) => (_e: unknown, x: string) => setV({ ...v, [k]: x });
  const refresh = () => qc.invalidateQueries({ queryKey: ["admin-templates"] });
  const create = useMutation({
    mutationFn: () =>
      apiSend<BadgeTemplate>("/api/v1/admin/templates", token, "POST", {
        name: v.name,
        description: v.description || null,
        org_unit_id: v.org_unit_id || null,
        defaults: {
          title: v.title || undefined,
          short_description: v.short_description || undefined,
          criteria_narrative: v.criteria_narrative || undefined,
          evidence_description: v.evidence_description || undefined,
          category: v.category || undefined,
          validity_days: v.validity_days ? Number(v.validity_days) : undefined,
          skills: v.skills
            ? v.skills.split("\n").map((s) => s.trim()).filter(Boolean).map((name) => ({ name }))
            : undefined,
          artwork: {
            template: v.artwork_template || undefined,
            primary_colour: v.primary_colour || undefined,
            guidance: v.artwork_guidance || undefined,
          },
        },
      }),
    onSuccess: () => {
      setV(EMPTY);
      refresh();
    },
  });
  const archive = useMutation({
    mutationFn: (t: BadgeTemplate) =>
      apiSend(`/api/v1/admin/templates/${t.id}`, token, "PATCH", { status: t.status === "active" ? "archived" : "active" }),
    onSuccess: refresh,
  });
  const starters = useMutation({
    mutationFn: () => apiSend<BadgeTemplate[]>("/api/v1/admin/templates/starters", token, "POST", {}),
    onSuccess: refresh,
  });
  return (
    <AdminPage title="Badge templates">
      <Text as="p">
        Templates give authors a consistent starting point: wording, criteria structure, evidence expectations, artwork
        conventions, skills terms and a standard validity period. Authors can change anything before review.
      </Text>
      {q.isPending && <Loading what="templates" />}
      {q.isError && <ErrorAlert error={q.error} />}
      {(q.data ?? []).map((t) => (
        <View key={t.id} as="div" borderWidth="small" borderRadius="medium" padding="small" margin="0 0 small" display="block">
          <Heading level="h2" margin="0">
            {t.name}
            {t.status === "archived" ? " (archived)" : ""}
          </Heading>
          <Text as="p" size="small">
            {t.org_unit_name ? `For ${t.org_unit_name}` : "Institution-wide"}
            {t.description ? ` · ${t.description}` : ""}
          </Text>
          <Text as="p" size="small">
            Pre-fills: {prefills(t.defaults)}
          </Text>
          <Button size="small" onClick={() => archive.mutate(t)}>
            {t.status === "active" ? `Archive ${t.name}` : `Restore ${t.name}`}
          </Button>
        </View>
      ))}
      {archive.isError && <ErrorAlert error={archive.error} />}
      <View as="section" display="block" maxWidth="40rem" margin="medium 0 0">
        <Heading level="h2" margin="0 0 small">
          Ready-made templates
        </Heading>
        <Text as="p">
          Starting points for badges outside modules: volunteering hours, workshop attendance, event participation and
          CPD activity. Templates you already have with the same name are left alone.
        </Text>
        <Button onClick={() => starters.mutate()} interaction={starters.isPending ? "disabled" : "enabled"}>
          Add ready-made templates
        </Button>
        {starters.isSuccess && (
          <Text as="p" role="status">
            {starters.data.length
              ? `Added ${starters.data.length} template${starters.data.length === 1 ? "" : "s"}.`
              : "You already have all the ready-made templates."}
          </Text>
        )}
        {starters.isError && <ErrorAlert error={starters.error} />}
      </View>
      <TemplatePacks onInstalled={refresh} />
      <View as="section" display="block" maxWidth="40rem" margin="medium 0 0">
        <Heading level="h2" margin="0 0 small">
          New template
        </Heading>
        <TextInput maxLength={120} renderLabel="Template name" value={v.name} onChange={set("name")} />
        <TextInput maxLength={2000} renderLabel="What it is for" value={v.description} onChange={set("description")} />
        <SimpleSelect renderLabel="Available to" value={v.org_unit_id} onChange={(_e, { value }) => setV({ ...v, org_unit_id: String(value) })}>
          <SimpleSelect.Option id="t-all" value="">
            The whole institution
          </SimpleSelect.Option>
          {(units.data ?? [])
            .filter((u) => u.manageable)
            .map((u) => (
              <SimpleSelect.Option key={u.id} id={`t-${u.id}`} value={u.id}>
                {u.name}
              </SimpleSelect.Option>
            ))}
        </SimpleSelect>
        <TextInput maxLength={120} renderLabel="Title pattern" value={v.title} onChange={set("title")} />
        <TextInput maxLength={280} renderLabel="Short description" value={v.short_description} onChange={set("short_description")} />
        <TextInput maxLength={60} renderLabel="Category" value={v.category} onChange={set("category")} />
        <LimitedTextArea maxLength={4000} label="Criteria structure" value={v.criteria_narrative} onChange={(e) => setV({ ...v, criteria_narrative: e.target.value })} />
        <LimitedTextArea maxLength={2000} label="Evidence expectations" value={v.evidence_description} onChange={(e) => setV({ ...v, evidence_description: e.target.value })} />
        <TextArea label="Skills terms (one per line)" value={v.skills} onChange={(e) => setV({ ...v, skills: e.target.value })} />
        <NumberInput
          renderLabel="Standard validity (days, blank for no expiry)"
          showArrows={false}
          value={v.validity_days}
          onChange={(_e, x) => setV({ ...v, validity_days: x })}
          width="14rem"
        />
        <TextInput maxLength={40} renderLabel="Artwork style (shield, circle, hexagon…)" value={v.artwork_template} onChange={set("artwork_template")} />
        <ColourField
          label="Artwork colour"
          optional
          value={v.primary_colour}
          onChange={(x) => setV((p) => ({ ...p, primary_colour: x }))}
        />
        <LimitedTextArea maxLength={1000} label="Artwork guidance" value={v.artwork_guidance} onChange={(e) => setV({ ...v, artwork_guidance: e.target.value })} />
        {create.isError && <ErrorAlert error={create.error} />}
        <Button color="primary" margin="small 0" onClick={() => create.mutate()} interaction={v.name.trim().length >= 3 ? "enabled" : "disabled"}>
          Save template
        </Button>
      </View>
    </AdminPage>
  );
}

/** Packs of graduate attributes and templates, such as the University of Liverpool one. */
function TemplatePacks({ onInstalled }: { onInstalled: () => void }) {
  const { token } = useAuth();
  const qc = useQueryClient();
  const isInstAdmin = roleFlags(useMe().data).isInstAdmin;
  const packs = useQuery({
    queryKey: ["template-packs"],
    enabled: isInstAdmin,
    queryFn: () => apiFetch<TemplatePack[]>("/api/v1/admin/template-packs", token),
  });
  const install = useMutation({
    mutationFn: (key: string) =>
      apiSend<{ attributes: GraduateAttribute[]; hallmarks?: GraduateAttribute[]; award_categories?: GraduateAttribute[]; templates: BadgeTemplate[] }>(
        `/api/v1/admin/template-packs/${key}/install`,
        token,
        "POST",
        {},
      ),
    onSuccess: () => {
      onInstalled();
      qc.invalidateQueries({ queryKey: ["graduate-attributes"] });
      qc.invalidateQueries({ queryKey: ["hallmarks"] });
      qc.invalidateQueries({ queryKey: ["award-categories"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
    },
  });
  if (!isInstAdmin || !packs.data?.length) return null;
  return (
    <View as="section" display="block" maxWidth="40rem" margin="medium 0 0">
      <Heading level="h2" margin="0 0 small">
        Template packs
      </Heading>
      <Text as="p">
        A pack adds graduate attributes, Liverpool Hallmarks, Liverpool Advantage Award categories and templates written
        around them. Anything you already have with the same name
        is left alone, and you can change everything afterwards.
      </Text>
      {packs.data.map((p) => (
        <View key={p.key} as="div" borderWidth="small" borderRadius="medium" padding="small" margin="0 0 small" display="block">
          <Heading level="h3" margin="0">
            {p.name}
          </Heading>
          <Text as="p">{p.description}</Text>
          <Text as="p" size="small">
            Graduate attributes: {p.attributes.join(", ")}.
          </Text>
          {(p.hallmarks ?? []).length > 0 && (
            <Text as="p" size="small">
              Liverpool Hallmarks: {(p.hallmarks ?? []).join(", ")}.
            </Text>
          )}
          {(p.award_categories ?? []).length > 0 && (
            <Text as="p" size="small">
              Liverpool Advantage Award categories: {(p.award_categories ?? []).join(", ")}.
            </Text>
          )}
          <Text as="p" size="small">
            Templates: {p.templates.join(", ")}.
          </Text>
          <Button onClick={() => install.mutate(p.key)} interaction={install.isPending ? "disabled" : "enabled"}>
            Add the {p.name} pack
          </Button>
        </View>
      ))}
      {install.isSuccess && (
        <Text as="p" role="status">
          {install.data.attributes.length +
          (install.data.hallmarks ?? []).length +
          (install.data.award_categories ?? []).length +
          install.data.templates.length
            ? `Added ${install.data.attributes.length} graduate attribute${install.data.attributes.length === 1 ? "" : "s"}, ${(install.data.hallmarks ?? []).length} hallmark${(install.data.hallmarks ?? []).length === 1 ? "" : "s"}, ${(install.data.award_categories ?? []).length} award categor${(install.data.award_categories ?? []).length === 1 ? "y" : "ies"} and ${install.data.templates.length} template${install.data.templates.length === 1 ? "" : "s"}.`
            : "You already have everything in this pack."}
        </Text>
      )}
      {install.isError && <ErrorAlert error={install.error} />}
    </View>
  );
}
