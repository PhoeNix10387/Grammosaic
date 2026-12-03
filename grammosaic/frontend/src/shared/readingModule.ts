/** A browser caches failed module imports. Retry the same build under a fresh URL. */
export function readingModule<T>(name: string, load: () => Promise<T>, attempt: number): Promise<T> {
  if (!attempt) return load();
  const manifest = document.querySelector<HTMLMetaElement>('meta[name="reader-modules"]');
  const file: string | undefined = manifest ? JSON.parse(manifest.content)[name] : undefined;
  if (!file) return load();
  const url = new URL(file, document.baseURI);
  url.searchParams.set("retry", String(Date.now()));
  return import(/* @vite-ignore */ url.href);
}
