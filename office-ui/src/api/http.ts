export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: string,
  ) {
    super(detail);
    this.name = "ApiError";
  }
}

export interface HttpClientOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
}

export class HttpClient {
  readonly baseUrl: string;
  readonly fetchImpl: typeof fetch;

  constructor(options: HttpClientOptions = {}) {
    this.baseUrl = options.baseUrl ?? "";
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
  }

  headers(extra?: HeadersInit): Headers {
    return new Headers(extra);
  }

  /** One in-flight refresh so a burst of 401s does not stampede the Dashboard. */
  private refreshInflight: Promise<boolean> | null = null;

  refreshSession(): Promise<boolean> {
    if (!this.refreshInflight) {
      const pending = this.fetchImpl(`${this.baseUrl}/v1/auth/refresh`, {
        method: "POST",
        credentials: "include",
      }).then((response) => response.ok);
      this.refreshInflight = pending.finally(() => {
        this.refreshInflight = null;
      });
    }
    return this.refreshInflight;
  }

  async request<T>(path: string, init: RequestInit = {}, allowRefresh = true): Promise<T> {
    const headers = this.headers(init.headers);
    if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
      ...init,
      headers,
      credentials: "include",
    });
    if (response.status === 401 && allowRefresh && !path.startsWith("/v1/auth/")) {
      if (await this.refreshSession()) return this.request(path, init, false);
    }
    if (!response.ok) {
      let detail = `${response.status} ${response.statusText}`.trim();
      try {
        const body = await response.json() as { detail?: string };
        if (body.detail) detail = body.detail;
      } catch { /* non-JSON error */ }
      throw new ApiError(response.status, detail);
    }
    if (response.status === 204) return undefined as T;
    return await response.json() as T;
  }
}

export const api = new HttpClient();
