import { saveBlob } from "./clipboard";

/** Build and download a Word file. The Word library loads only when this runs. */
export async function exportToWord(markdown, filename, opts = {}) {
  const { buildDocx } = await import("./docxExport");
  const { blob, warnings } = await buildDocx(markdown, opts);
  saveBlob(blob, filename);
  return warnings;
}

export const safeFilename = (s) =>
  String(s || "").replace(/[\\/:*?"<>|]+/g, "").replace(/\s+/g, " ").trim().slice(0, 120);
