const image = String.raw`\[img(?:=[^\]\r\n]+)?\]\s*(https://[^\s\[\]]+)\s*\[/img\]`;
const leadingPoster = new RegExp(
  String.raw`^\s*(?:\[center\]\s*${image}\s*\[/center\]|${image})`,
  "i",
);

export function descriptionPoster(description: string): string {
  const match = description.match(leadingPoster);
  if (!match) return "";
  try {
    const selected = match[1] || match[2];
    const url = new URL(selected);
    return url.protocol === "https:" && !url.username && !url.password
      ? selected
      : "";
  } catch {
    return "";
  }
}

export function posterKey(url: string): string {
  try {
    const parsed = new URL(url);
    return /^img\d+\.doubanio\.com$/.test(parsed.hostname)
      ? parsed.pathname.split("/").at(-1) || url
      : url;
  } catch {
    return url;
  }
}

export function selectPoster(description: string, url: string): string {
  if (!/^https:\/\/[^\s\[\]]+$/.test(url))
    throw new Error("Invalid poster URL");
  const match = description.match(leadingPoster);
  return (
    `[img]${url}[/img]` +
    (match ? description.slice(match[0].length) : `\n\n${description}`)
  );
}
