import { createContext, useContext, useState, type ReactNode } from "react";

const StatusContext = createContext<(message: string) => void>(() => undefined);

export function StatusProvider({ children }: { children: ReactNode }) {
  const [message, setMessage] = useState("");
  return (
    <StatusContext.Provider value={setMessage}>
      {children}
      <div className="live" aria-live="polite" aria-atomic="true">
        {message}
      </div>
    </StatusContext.Provider>
  );
}

export function useStatus() {
  return useContext(StatusContext);
}
