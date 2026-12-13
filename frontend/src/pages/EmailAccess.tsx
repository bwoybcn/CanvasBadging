// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Keeping access to badges after leaving (product review recommendation 15).
 *
 * While still a student: add an address of your own (`PersonalEmail`, on Keeping your badges),
 * confirmed from the link sent to it (`ConfirmEmail`). After leaving: ask for a sign-in link
 * at that address (`EmailSignIn`) and open it (`FinishEmailSignIn`). The link's code travels in
 * the address's fragment (`#code=…`), which never reaches a server or a log.
 */
import {
  Alert,
  Button,
  Heading,
  SimpleSelect,
  Spinner,
  Text,
  TextInput,
  View,
} from "@instructure/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type FormEvent,
  type ReactNode,
  useEffect,
  useRef,
  useState,
} from "react";
import { useNavigate, useSearchParams } from "react-router";

import {
  apiFetch,
  apiSend,
  problemText,
  type EmailSession,
  type PersonalEmail as PersonalEmailState,
  type SignInInstitution,
} from "../api";
import { useAuth } from "../auth";
import { PRODUCT_NAME } from "../brand";
import { AppLink } from "../components/AppLink";
import { ConfirmButton } from "../components/ConfirmButton";
import { STORAGE_KEY } from "../session";

function codeFromFragment(): string {
  return (
    new URLSearchParams(window.location.hash.replace(/^#/, "")).get("code") ??
    ""
  );
}

/** Take the code out of the address bar once it has been read, so it is not bookmarked. */
function forgetFragment(): void {
  if (window.location.hash)
    window.history.replaceState(
      null,
      "",
      window.location.pathname + window.location.search,
    );
}

function Frame({ title, children }: { title: string; children: ReactNode }) {
  useEffect(() => {
    document.title = `${title} · Badges`;
  }, [title]);
  return (
    <View
      as="main"
      padding="large"
      maxWidth="40rem"
      margin="0 auto"
      display="block"
    >
      <Heading level="h1" margin="0 0 small">
        {title}
      </Heading>
      {children}
    </View>
  );
}

/** Ask for a sign-in link at a personal address (no session). */
export function EmailSignIn() {
  const [params] = useSearchParams();
  const [address, setAddress] = useState("");
  const [chosen, setChosen] = useState<string | null>(
    params.get("institution"),
  );
  const places = useQuery({
    queryKey: ["sign-in-institutions"],
    queryFn: () =>
      apiFetch<SignInInstitution[]>("/api/v1/email-sign-in/institutions", null),
  });
  const list = places.data ?? [];
  const institution = chosen ?? (list.length === 1 ? list[0].slug : null);
  const start = useMutation({
    mutationFn: () =>
      apiSend<{ message: string }>("/api/v1/email-sign-in", null, "POST", {
        institution,
        address,
      }),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (institution && address.trim()) start.mutate();
  };
  return (
    <Frame title="Sign in to your badges">
      <Text as="p">
        If you have left the university, you can still open your badges with the
        address of your own you added while you were here. Students who are
        still here open Badges from the course menu in Canvas.
      </Text>
      {places.isPending && <Spinner renderTitle="Loading" size="x-small" />}
      {places.data && list.length === 0 && (
        <Alert variant="info" margin="small 0">
          Signing in by email is not available at the moment.
        </Alert>
      )}
      {start.isSuccess ? (
        <Alert variant="success" margin="medium 0">
          {start.data.message} Open it on this device or another one.
        </Alert>
      ) : (
        list.length > 0 && (
          <form onSubmit={submit} noValidate>
            {list.length > 1 && !params.get("institution") && (
              <SimpleSelect
                renderLabel="University"
                value={institution ?? ""}
                onChange={(_e, { value }) => setChosen(String(value))}
              >
                <SimpleSelect.Option id="none" value="" isDisabled>
                  Choose
                </SimpleSelect.Option>
                {list.map((i) => (
                  <SimpleSelect.Option key={i.slug} id={i.slug} value={i.slug}>
                    {i.name}
                  </SimpleSelect.Option>
                ))}
              </SimpleSelect>
            )}
            <View as="div" margin="small 0">
              <TextInput
                renderLabel="Your email address"
                type="email"
                autoComplete="email"
                value={address}
                onChange={(_e, v) => setAddress(v)}
              />
            </View>
            <Button
              type="submit"
              color="primary"
              interaction={
                start.isPending || !institution ? "disabled" : "enabled"
              }
            >
              Email me a sign-in link
            </Button>
            {start.isError && (
              <Text as="p" color="danger">
                {problemText(start.error)}
              </Text>
            )}
          </form>
        )
      )}
    </Frame>
  );
}

/** Open a sign-in link: swap its code for a session, then show My badges. */
export function FinishEmailSignIn() {
  const { setToken } = useAuth();
  const navigate = useNavigate();
  const [code] = useState(codeFromFragment);
  const finish = useMutation({
    mutationFn: () =>
      apiSend<EmailSession>("/api/v1/email-sign-in/finish", null, "POST", {
        code: code,
      }),
    onSuccess: (data) => {
      try {
        window.sessionStorage.setItem(STORAGE_KEY, data.token);
      } catch {
        /* storage blocked: the in-memory token still works for this page */
      }
      setToken(data.token);
      navigate("/me/credentials", { replace: true });
    },
  });
  const started = useRef(false);
  useEffect(() => {
    forgetFragment();
    if (!started.current && code) {
      started.current = true;
      finish.mutate();
    }
  }, [finish, code]);
  return (
    <Frame title="Signing you in">
      {(finish.isPending || finish.isIdle) && code && (
        <Spinner renderTitle="Signing you in" />
      )}
      {(finish.isError || !code) && (
        <Alert variant="error" margin="small 0">
          {finish.isError
            ? problemText(finish.error)
            : "This page needs the whole link from the email."}{" "}
          <AppLink to="/sign-in">Ask for a new link</AppLink>.
        </Alert>
      )}
    </Frame>
  );
}

/** Open the link sent to a new personal address (no session needed: it may be on a phone). */
export function ConfirmEmail() {
  const [code] = useState(codeFromFragment);
  const confirm = useMutation({
    mutationFn: () =>
      apiSend<{ institution_name: string }>(
        "/api/v1/personal-email/confirm",
        null,
        "POST",
        {
          code: code,
        },
      ),
  });
  const started = useRef(false);
  useEffect(() => {
    forgetFragment();
    if (!started.current && code) {
      started.current = true;
      confirm.mutate();
    }
  }, [confirm, code]);
  return (
    <Frame title="Confirm your email address">
      {confirm.isPending && <Spinner renderTitle="Confirming" />}
      {confirm.isSuccess && (
        <Alert variant="success" margin="small 0">
          Your address is confirmed. After you leave{" "}
          {confirm.data.institution_name}, sign in to your badges with it from
          the {PRODUCT_NAME} sign-in page. The email about each new badge now
          goes to this address too.
        </Alert>
      )}
      {(confirm.isError || !code) && (
        <Alert variant="error" margin="small 0">
          {confirm.isError
            ? problemText(confirm.error)
            : "This page needs the whole link from the email."}{" "}
          Add the address again from Keeping your badges to get a new link.
        </Alert>
      )}
    </Frame>
  );
}

/** Add, show or remove the personal address (on Keeping your badges; needs a session). */
export function PersonalEmail() {
  const { token } = useAuth();
  const qc = useQueryClient();
  const [address, setAddress] = useState("");
  const state = useQuery({
    queryKey: ["personal-email", token],
    queryFn: () =>
      apiFetch<PersonalEmailState>("/api/v1/learners/me/personal-email", token),
  });
  const add = useMutation({
    mutationFn: () =>
      apiSend<{ sent_to: string }>(
        "/api/v1/learners/me/personal-email",
        token,
        "PUT",
        { address },
      ),
  });
  const remove = useMutation({
    mutationFn: () =>
      apiSend<PersonalEmailState>(
        "/api/v1/learners/me/personal-email",
        token,
        "DELETE",
      ),
    onSuccess: (data) => qc.setQueryData(["personal-email", token], data),
  });
  const s = state.data;
  if (!s)
    return state.isPending ? (
      <Spinner renderTitle="Loading" size="x-small" />
    ) : null;
  if (!s.available)
    return (
      <Text as="p">
        Signing in by email is not switched on here yet. Until it is, download
        your certificates and credential files before you leave.
      </Text>
    );
  return (
    <View as="div" data-testid="personal-email">
      {s.confirmed ? (
        <>
          <Text as="p">
            After you leave, sign in with <strong>{s.address}</strong> at{" "}
            <a href={s.sign_in_page}>{s.sign_in_page}</a>. Bookmark that page
            now.
          </Text>
          <ConfirmButton
            label="Remove this address"
            consequence="Remove this address? You will not be able to sign in with it after you leave."
            confirmLabel="Remove"
            cancelLabel="Keep it"
            busy={remove.isPending}
            onConfirm={() => remove.mutate()}
          />
        </>
      ) : add.isSuccess ? (
        <Alert variant="success" margin="small 0">
          We sent a link to {add.data.sent_to}. Open it within 24 hours to
          confirm the address.
        </Alert>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (address.trim()) add.mutate();
          }}
          noValidate
        >
          <Text as="p">
            Add an email address of your own, one you will keep after your
            university account closes. We send a link to it to check it is
            yours.
          </Text>
          <View as="div" margin="small 0">
            <TextInput
              renderLabel="Your own email address"
              type="email"
              autoComplete="email"
              value={address}
              onChange={(_e, v) => setAddress(v)}
            />
          </View>
          <Button
            type="submit"
            interaction={add.isPending ? "disabled" : "enabled"}
          >
            Send me a link to confirm it
          </Button>
          {add.isError && (
            <Text as="p" color="danger">
              {problemText(add.error)}
            </Text>
          )}
        </form>
      )}
    </View>
  );
}
