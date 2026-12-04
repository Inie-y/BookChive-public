import type React from "react";

declare global {
  interface ImportMeta {
    env: {
      DEV?: boolean;
      [key: string]: unknown;
    };
  }

  interface Window {
    __bcMockMode?: boolean;
    __bcLongOps?: {
      start?: (id: string, kind: string, label?: string) => void;
      update?: (id: string, patch: Record<string, unknown>) => void;
      end?: (id: string) => void;
    };
  }

  namespace React {
    interface CSSProperties {
      [key: `--${string}`]: string | number | undefined;
    }
  }
}

export {};
