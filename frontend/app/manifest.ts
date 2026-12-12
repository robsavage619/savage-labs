import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Savage Labs",
    short_name: "Savage Labs",
    description: "A sports-science lab with a sample size of one.",
    start_url: "/",
    display: "standalone",
    background_color: "#090b17",
    theme_color: "#090b17",
    shortcuts: [
      { name: "Training", url: "/training" },
      { name: "Recovery", url: "/recovery" },
      { name: "Research Lab", url: "/lab" },
    ],
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  };
}
