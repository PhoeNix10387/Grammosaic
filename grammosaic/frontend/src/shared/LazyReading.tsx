import { useEffect, useState, type ComponentType } from "react";

/** Keep a failed on-demand reader local so the research and unsent message stay mounted. */
export function lazyReading<P extends object>(label: string, load: (attempt: number) => Promise<ComponentType<P>>) {
  let cached: ComponentType<P> | undefined;
  return function Reading(props: P) {
    const [component, setComponent] = useState(() => cached);
    const [attempt, setAttempt] = useState(0);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
      if (component) return;
      let active = true;
      load(attempt).then(value => {
        cached = value;
        if (active) setComponent(() => value);
      }, () => { if (active) setFailed(true); });
      return () => { active = false; };
    }, [attempt, component]);
    const Component = component;
    if (Component) return <Component {...props} />;
    if (failed) return <div role="alert">{label}暂时无法打开。 <button type="button" onClick={() => {
      setFailed(false);
      setAttempt(n => n + 1);
    }}>重试</button></div>;
    return <div role="status">正在打开{label}…</div>;
  };
}
