import React from "react";
import { Portal } from "./Portal";
import { useBackLayer } from "../data/backLayers";

interface SheetProps {
  onClose: () => void;
  className?: string;
  overlayClassName?: string;
  children: React.ReactNode;
}

export function Sheet({ onClose, className, overlayClassName, children }: SheetProps) {
  useBackLayer(onClose);
  return (
    <Portal>
      <div className={overlayClassName ? `sheet ${overlayClassName}` : "sheet"} onClick={onClose}>
        <div className={className ? `sheet-card ${className}` : "sheet-card"} onClick={e => e.stopPropagation()}>
          <div className="sheet-grip" />
          {children}
        </div>
      </div>
    </Portal>
  );
}
