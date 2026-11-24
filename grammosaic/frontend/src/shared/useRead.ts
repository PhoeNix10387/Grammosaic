import { useEffect, useState } from "react";
export function useRead<T>(
  key: string,
  load: (signal: AbortSignal) => Promise<T>,
) {
  const [result, setResult] = useState<{
    key: string;
    value?: T;
    error?: string;
  }>({ key: "" });
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!key) return;
    const c = new AbortController();
    load(c.signal)
      .then((value) => {
        if (!c.signal.aborted) setResult({ key, value });
      })
      .catch((e) => {
        if (!c.signal.aborted) setResult({ key, error: e.message });
      });
    return () => c.abort();
  }, [key, retry]);
  return {
    value: result.key === key ? result.value : undefined,
    error: result.key === key ? result.error : undefined,
    retry: () => setRetry((n) => n + 1),
  };
}
