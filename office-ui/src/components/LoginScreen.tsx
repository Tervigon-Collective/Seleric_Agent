import { useState, type FormEvent } from "react";
import { ApiError, api } from "../api/http";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSessionStore } from "../stores/session";

/** Dashboard email and password. The Agent never stores the password. */
export function LoginScreen() {
  const load = useSessionStore((s) => s.load);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [needsCode, setNeedsCode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await api.request("/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: email.trim(),
          password,
          ...(code.trim() ? { two_factor_code: code.trim() } : {}),
        }),
      });
      await load();
    } catch (reason) {
      const detail = reason instanceof ApiError ? reason.detail : "Sign-in failed";
      if (/2fa/i.test(detail)) setNeedsCode(true);
      setError(detail);
    } finally {
      setPending(false);
    }
  };

  return (
    <main className="grid min-h-dvh place-items-center bg-background px-4 text-foreground">
      <form onSubmit={(event) => void submit(event)} className="w-full max-w-sm space-y-4 rounded-xl border bg-background p-6 shadow-[var(--shadow)]">
        <div className="flex items-center gap-2">
          <span aria-hidden="true" className="grid size-7 place-items-center rounded-[7px] bg-foreground text-sm font-semibold text-background">S</span>
          <h1 className="font-serif text-2xl font-medium tracking-tight">Seleric</h1>
        </div>
        <p className="text-sm text-muted-foreground">Sign in with your Dashboard account.</p>
        {error && (
          <Alert variant="destructive" role="alert">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        <div className="space-y-1.5">
          <Label htmlFor="login-email">Email</Label>
          <Input
            id="login-email"
            type="email"
            autoComplete="username"
            autoFocus={!needsCode}
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="login-password">Password</Label>
          <Input
            id="login-password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        {needsCode && (
          <div className="space-y-1.5">
            <Label htmlFor="login-code">Authentication code</Label>
            <Input
              id="login-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              required
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          </div>
        )}
        <Button type="submit" className="w-full" disabled={pending}>
          {pending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </main>
  );
}
