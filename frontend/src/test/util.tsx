// SPDX-License-Identifier: AGPL-3.0-or-later
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";

import { AppRoutes, Providers } from "../App";

export function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

export const STAFF_ME = {
  id: "u-lec",
  display_name: "Lee Lecturer",
  institution: {
    id: "i-1",
    slug: "demo",
    name: "Demo University",
    is_demo: true,
  },
  memberships: [
    {
      role: "lecturer",
      scope_type: "course",
      scope_id: "c-1",
      scope_name: "Study Skills 101",
    },
  ],
  session_method: "dev",
  // The server works these out from the roles (authz/roles.py); the screens only read them.
  is_student: false,
  is_staff: true,
  is_admin: false,
  is_inst_admin: false,
  may_review: false,
};

/** The same person as a student in one course and nothing else. */
export const STUDENT_ME = {
  ...STAFF_ME,
  is_student: true,
  is_staff: false,
  memberships: [
    {
      role: "student",
      scope_type: "course",
      scope_id: "c-1",
      scope_name: "S",
    },
  ],
};

export interface Call {
  url: string;
  method: string;
  body: unknown;
  headers: Record<string, string>;
}

/** Stubs fetch with a route table of "METHOD /path" -> response body (or function). */
export function stubApi(
  routes: Record<string, unknown | ((body: unknown) => unknown)>,
) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      const headers: Record<string, string> = {};
      new Headers(init?.headers).forEach((v, k) => (headers[k] = v));
      calls.push({ url, method, body, headers });
      const key = `${method} ${url}`;
      if (key in routes) {
        const r = routes[key];
        const out =
          typeof r === "function" ? (r as (b: unknown) => unknown)(body) : r;
        if (out instanceof Response) return out;
        return json(out);
      }
      if (method === "GET" && url === "/api/v1/learners/me")
        return json(STAFF_ME);
      // The home page's to-do list: empty unless a test says otherwise.
      if (method === "GET" && url === "/api/v1/learners/me/todo")
        return json({ tasks: [] });
      if (method === "GET" && url === "/api/v1/learners/me/email")
        return json({
          address: "lee@example.ac.uk",
          badges: true,
          tasks: true,
          offer_tasks: true,
          service_on: true,
        });
      return json(
        { status: 404, code: "NOT_FOUND", title: `No stub for ${key}` },
        404,
      );
    }),
  );
  return calls;
}

export function renderAt(path: string) {
  return render(
    <Providers token="t0k">
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </Providers>,
  );
}
