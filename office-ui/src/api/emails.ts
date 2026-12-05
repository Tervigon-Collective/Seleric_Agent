import { api } from "./http";

export type EmailStatus = "draft" | "sending" | "submitted" | "failed" | "unknown";
export interface EmailState {
  approval_id: string; version: number; status: EmailStatus; error: string;
  provider_message_id: string | null; to: string[]; subject: string;
}

export interface EmailContact { name: string; email: string }
export interface EmailContacts {
  contacts: EmailContact[];
  groups: Record<string, string[]>;
  allowed_domains: string[];
}

export const getEmail = (id: string) =>
  api.request<EmailState>(`/v1/emails/${encodeURIComponent(id)}`);
export const approveEmail = (id: string, version: number) =>
  api.request<EmailState>(`/v1/emails/${encodeURIComponent(id)}/approve`, {
    method: "POST", body: JSON.stringify({ version }),
  });

export const listEmailContacts = () =>
  api.request<EmailContacts>("/v1/emails/contacts");
export const addEmailContact = (name: string, email: string) =>
  api.request<EmailContacts>("/v1/emails/contacts", {
    method: "POST", body: JSON.stringify({ name, email }),
  });
export const removeEmailContact = (email: string) =>
  api.request<EmailContacts>(`/v1/emails/contacts/${encodeURIComponent(email)}`, { method: "DELETE" });
