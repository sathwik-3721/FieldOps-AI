/** Resize to fit 1024 px and re-encode as JPEG, stepping quality down until it is <= 200 KB. */
const MAX_EDGE = 1024;
const MAX_BYTES = 200 * 1024;

export async function compressPhoto(file: File): Promise<{ base64: string; dataUrl: string; bytes: number }> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();

  for (const q of [0.82, 0.7, 0.58, 0.46, 0.35]) {
    const dataUrl = canvas.toDataURL("image/jpeg", q);
    const base64 = dataUrl.slice(dataUrl.indexOf(",") + 1);
    const bytes = Math.floor((base64.length * 3) / 4);
    if (bytes <= MAX_BYTES || q === 0.35) return { base64, dataUrl, bytes };
  }
  throw new Error("unreachable");
}
