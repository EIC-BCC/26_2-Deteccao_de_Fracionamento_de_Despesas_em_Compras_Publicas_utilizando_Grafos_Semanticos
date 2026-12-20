import {
  clearSessionState,
  fetchMe,
  loginRequest,
  logoutRequest,
} from "./auth";

const mockResponse = (body: unknown, ok = true, status = 200) => ({
  ok,
  status,
  json: async () => body,
}) as Response;

describe("cookie session authentication", () => {
  beforeEach(() => {
    clearSessionState();
    global.fetch = jest.fn();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test("login uses credentials and stores the CSRF token in memory", async () => {
    (global.fetch as jest.Mock).mockResolvedValue(
      mockResponse({ csrf_token: "csrf-value" })
    );

    await loginRequest("admin", "secret");

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/auth/login"),
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
      })
    );
  });

  test("authenticated requests rely on the cookie", async () => {
    (global.fetch as jest.Mock).mockResolvedValue(
      mockResponse({ id: 1, username: "admin", permissions: [] })
    );

    await fetchMe();

    const options = (global.fetch as jest.Mock).mock.calls[0][1];
    expect(options.credentials).toBe("include");
    expect(options.headers).toBeUndefined();
  });

  test("logout sends the CSRF token obtained during login", async () => {
    (global.fetch as jest.Mock)
      .mockResolvedValueOnce(mockResponse({ csrf_token: "csrf-value" }))
      .mockResolvedValueOnce(mockResponse(null, true, 204));

    await loginRequest("admin", "secret");
    await logoutRequest();

    const options = (global.fetch as jest.Mock).mock.calls[1][1];
    expect(options.credentials).toBe("include");
    expect(options.headers["X-CSRF-Token"]).toBe("csrf-value");
  });

  test("login reports a temporary throttle response", async () => {
    (global.fetch as jest.Mock).mockResolvedValue(
      mockResponse(
        { detail: "Muitas tentativas. Tente novamente mais tarde." },
        false,
        429
      )
    );

    await expect(loginRequest("admin", "wrong")).rejects.toThrow(
      "Muitas tentativas"
    );
  });
});
