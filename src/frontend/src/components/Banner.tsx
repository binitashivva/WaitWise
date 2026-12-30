interface BannerProps {
  kind: "error" | "warning" | "info";
  children: React.ReactNode;
}

export function Banner({ kind, children }: BannerProps) {
  return (
    <div role={kind === "error" ? "alert" : "status"} className={`banner banner-${kind}`}>
      {children}
    </div>
  );
}
