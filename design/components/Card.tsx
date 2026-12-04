import React from "react";

interface CardProps {
  className?: string;
  children: React.ReactNode;
}

export function Card({ className, children }: CardProps) {
  return <div className={className ? `util-card ${className}` : "util-card"}>{children}</div>;
}
