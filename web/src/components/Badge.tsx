import React from "react";

export type BadgeVariant = "default" | "success" | "warning" | "error" | "info" | "outline";

type BadgeProps = {
  children: React.ReactNode;
  variant?: BadgeVariant;
  icon?: React.ReactNode;
  onClick?: () => void;
  className?: string;
  title?: string;
};

export const Badge = ({
  children,
  variant = "default",
  icon,
  onClick,
  className = "",
  title
}: BadgeProps) => {
  let variantClass = "badge"; // default base class from index.css

  // Map our semantic variants to the existing CSS classes found in index.css
  switch (variant) {
    case "success":
      variantClass = "badge status-pill status-done"; // Blue/Greenish
      break;
    case "warning":
      variantClass = "badge status-pill status-pending"; // Yellow
      break;
    case "error":
      variantClass = "badge status-pill status-blocked"; // Red
      break;
    case "info":
      variantClass = "badge status-pill status-running"; // Orange (based on CSS) - or use custom
      break;
    case "outline":
      variantClass = "badge"; // Default outline style
      break;
    default:
      variantClass = "badge";
  }

  // If it has an icon, it might need extra padding or layout
  const combinedClassName = `${variantClass} ${className} ${onClick ? "cursor-pointer" : ""}`;

  return (
    <span
      className={combinedClassName}
      onClick={onClick}
      title={title}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: "6px",
        cursor: onClick ? "pointer" : "default"
      }}
    >
      {icon && <span className="badge-icon" style={{ display: "flex", alignItems: "center" }}>{icon}</span>}
      <span className="badge-label">{children}</span>
    </span>
  );
};
