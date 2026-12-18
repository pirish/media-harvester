import type { MediaType, Role } from "./client";

export type ChatPlatform = "telegram" | "whatsapp" | "irc";

export interface AuthorizedChatSender {
  sender_id: string;
  instance_id: string;
  platform: ChatPlatform;
  external_user_id: string;
  allowed_chat_id: string | null;
  display_label: string;
  role: Role;
  allowed_media_types: MediaType[];
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface AuthorizedChatSenderCreate {
  instance_id: string;
  external_user_id: string;
  allowed_chat_id?: string | null;
  display_label?: string;
  role: Role;
  allowed_media_types?: MediaType[];
  enabled?: boolean;
}

export interface AuthorizedChatSenderUpdate {
  allowed_chat_id?: string | null;
  display_label?: string;
  role?: Role;
  allowed_media_types?: MediaType[];
  enabled?: boolean;
}

export interface ChatCommandAuditEntry {
  audit_id: string;
  instance_id: string;
  platform: ChatPlatform;
  sender_ref: string;
  chat_ref: string;
  role: string | null;
  command: string;
  media_type: string | null;
  status: string;
  summary: string;
  latency_ms: number;
  created_at: string;
}

export interface ChatOpsInstanceStatus {
  instance_id: string;
  display_name: string;
  platform: ChatPlatform;
  enabled: boolean;
  enable_commands: boolean;
  transport: string;
  webhook_path: string | null;
  authorized_sender_count: number;
  listener_active: boolean;
  last_activity_at: string | null;
  last_error: string | null;
}

export interface ChatOpsStatus {
  process_role: string;
  enabled_media_types: MediaType[];
  instances: ChatOpsInstanceStatus[];
}

async function requestChatOpsJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(message);
  }
  if (resp.status === 204) {
    return undefined as unknown as T;
  }
  return (await resp.json()) as T;
}

export const chatopsApi = {
  getStatus(): Promise<ChatOpsStatus> {
    return requestChatOpsJson<ChatOpsStatus>("/api/v1/chatops/status");
  },
  listSenders(instanceId?: string): Promise<AuthorizedChatSender[]> {
    const q = instanceId ? `?instance_id=${encodeURIComponent(instanceId)}` : "";
    return requestChatOpsJson<AuthorizedChatSender[]>(`/api/v1/chatops/senders${q}`);
  },
  createSender(payload: AuthorizedChatSenderCreate): Promise<AuthorizedChatSender> {
    return requestChatOpsJson<AuthorizedChatSender>("/api/v1/chatops/senders", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateSender(
    senderId: string,
    payload: AuthorizedChatSenderUpdate,
  ): Promise<AuthorizedChatSender> {
    return requestChatOpsJson<AuthorizedChatSender>(
      `/api/v1/chatops/senders/${encodeURIComponent(senderId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },
  deleteSender(senderId: string): Promise<void> {
    return requestChatOpsJson<void>(`/api/v1/chatops/senders/${encodeURIComponent(senderId)}`, {
      method: "DELETE",
    });
  },
  listAudit(limit = 30): Promise<ChatCommandAuditEntry[]> {
    return requestChatOpsJson<ChatCommandAuditEntry[]>(`/api/v1/chatops/audit?limit=${limit}`);
  },
};
