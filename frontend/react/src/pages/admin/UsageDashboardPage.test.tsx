import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { UsageDashboardPage } from "./UsageDashboardPage";
import * as api from "../../utils/usageAnalyticsApi";

jest.mock("../../utils/usageAnalyticsApi");

const mocked = api as jest.Mocked<typeof api>;

describe("UsageDashboardPage", () => {
  test("shows administrative usage metrics", async () => {
    mocked.fetchUsageCatalog.mockResolvedValue({ features: ["consulta_semantica"] });
    mocked.fetchUsageOverview.mockResolvedValue({
      period: { start: "2026-10-01", end: "2026-10-30" },
      summary: { total_events: 12, active_users: 3, successful_logins: 4, average_duration_ms: 25, error_events: 1 },
      daily: [],
      by_feature: [{ feature_code: "consulta_semantica", events: 8, active_users: 3, average_duration_ms: 20, errors: 0 }],
      by_user: [{ user_id: 7, username: "auditor", events: 8, last_activity_at: "2026-10-30T12:00:00Z", features_used: 1 }],
    });
    mocked.fetchUsageEvents.mockResolvedValue({ total: 51, limit: 50, offset: 0, items: [{
      id: 1, occurred_at: "2026-10-30T12:00:00Z", request_id: "id", user_id: 7,
      username: "auditor", feature_code: "consulta_semantica", action_code: "consultar",
      source: "api", route_template: "/api/consulta_vs", http_method: "POST", response_status: 200, duration_ms: 20,
    }] });

    render(<UsageDashboardPage />);

    await waitFor(() => expect(screen.getByText("12")).toBeInTheDocument());
    expect(screen.getAllByText("auditor").length).toBeGreaterThan(0);
    expect(screen.getByText("200")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "usage.next" }));
    await waitFor(() => expect(mocked.fetchUsageEvents).toHaveBeenLastCalledWith(
      expect.any(Object), 50, 50
    ));
  });
});
