import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatOpsPanel } from "../components/ChatOpsPanel";

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ChatOpsPanel (Feature 013)", () => {
  it("renders Telegram/WhatsApp/IRC listeners, adds an authorized IRC sender, and displays audit logs", async () => {
    const createdSenders: Array<Record<string, unknown>> = [
      {
        sender_id: "snd-1",
        instance_id: "tg-1",
        platform: "telegram",
        external_user_id: "123456789",
        allowed_chat_id: null,
        display_label: "Alice Telegram",
        role: "admin",
        allowed_media_types: [],
        enabled: true,
        created_at: "2026-12-17T22:00:00Z",
        updated_at: "2026-12-17T22:00:00Z",
      },
    ];

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/v1/chatops/status")) {
        return new Response(
          JSON.stringify({
            process_role: "all",
            enabled_media_types: ["movies", "books"],
            instances: [
              {
                instance_id: "tg-1",
                display_name: "Telegram Bot",
                platform: "telegram",
                enabled: true,
                enable_commands: true,
                transport: "polling",
                webhook_path: null,
                authorized_sender_count: 1,
                listener_active: true,
                last_activity_at: "2026-12-17T22:05:00Z",
                last_error: null,
              },
              {
                instance_id: "wa-1",
                display_name: "WhatsApp Bridge",
                platform: "whatsapp",
                enabled: true,
                enable_commands: true,
                transport: "bridge:waha",
                webhook_path: "/api/v1/chatops/webhooks/whatsapp/wa-1",
                authorized_sender_count: 0,
                listener_active: false,
                last_activity_at: null,
                last_error: null,
              },
              {
                instance_id: "irc-1",
                display_name: "Libera IRC",
                platform: "irc",
                enabled: true,
                enable_commands: true,
                transport: "irc_tls",
                webhook_path: null,
                authorized_sender_count: 0,
                listener_active: true,
                last_activity_at: "2026-12-17T22:06:00Z",
                last_error: null,
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v1/chatops/senders") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(createdSenders), { status: 200 });
      }
      if (url.startsWith("/api/v1/chatops/senders") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        const added = {
          sender_id: "snd-2",
          platform: "irc",
          ...body,
          created_at: "2026-12-17T22:10:00Z",
          updated_at: "2026-12-17T22:10:00Z",
        };
        createdSenders.push(added);
        return new Response(JSON.stringify(added), { status: 201 });
      }
      if (url.startsWith("/api/v1/chatops/audit")) {
        return new Response(
          JSON.stringify([
            {
              audit_id: "aud-1",
              instance_id: "tg-1",
              platform: "telegram",
              sender_ref: "Alice Telegram",
              chat_ref: "123456789",
              role: "admin",
              command: "/queue",
              media_type: null,
              status: "succeeded",
              summary: "Download queue is empty.",
              latency_ms: 12,
              created_at: "2026-12-17T22:07:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    });

    renderWithQuery(<ChatOpsPanel enabledMediaTypes={["movies", "books"]} />);

    await waitFor(() => {
      expect(screen.getByText("Telegram Bot")).toBeInTheDocument();
      expect(screen.getByText("WhatsApp Bridge")).toBeInTheDocument();
      expect(screen.getByText("Libera IRC")).toBeInTheDocument();
    });

    expect(screen.getByText("/api/v1/chatops/webhooks/whatsapp/wa-1")).toBeInTheDocument();
    expect(screen.getAllByText("Alice Telegram").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("/queue")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Chat Target"), { target: { value: "irc-1" } });
    fireEvent.change(screen.getByLabelText("Sender Identity"), {
      target: { value: "account:bob" },
    });
    fireEvent.change(screen.getByLabelText("Sender Label"), { target: { value: "Bob IRC" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Authorized Sender" }));

    await waitFor(() => {
      expect(screen.getByText("account:bob")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalled();
  });
});
