import { useEffect, useState } from "react";
import { Toast } from "../components/Toast/Toast";
import { finishReturn, type ReturnResult } from "./flow";

function words(result: ReturnResult): string {
  switch (result.kind) {
    case "connected":
      return result.answered
        ? `Connected Google account ${result.account}. The agent can carry on.`
        : `Connected Google account ${result.account}.`;
    case "denied":
      return "Google wasn't connected: you didn't allow it.";
    case "failed":
      return "Couldn't finish connecting Google. Try again.";
  }
}

/** Finishes a Google consent this page was sent back from, and says how it went. */
export function ConnectReturn() {
  const [result, setResult] = useState<ReturnResult | null>(null);

  useEffect(() => {
    void finishReturn().then(setResult);
  }, []);

  return result === null ? null : <Toast>{words(result)}</Toast>;
}
