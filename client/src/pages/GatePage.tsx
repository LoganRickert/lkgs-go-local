import { useState } from "react";
import { api } from "../api";

export function GatePage({ onUnlock }: { onUnlock: () => void }) {
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState("");

  return (
    <main className="gate">
      <section className="panel">
      <h1>LKGS Local</h1>
      <form
        className="fields"
        onSubmit={(event) => {
          event.preventDefault();
          api.login(passphrase).then(onUnlock).catch(() => setError("Passphrase does not match"));
        }}
      >
        <label>
          Passphrase
          <input type="password" value={passphrase} onChange={(event) => setPassphrase(event.target.value)} autoComplete="current-password" />
        </label>
        <button type="submit">Unlock</button>
        {error && <p className="error">{error}</p>}
      </form>
      </section>
    </main>
  );
}
