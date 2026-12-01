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

/** Keep PT-Gen prose separate from the cover stored in release details. */
export function withoutPoster(description: string): string {
  const match = description.match(leadingPoster);
  return match ? description.slice(match[0].length).trimStart() : description;
}

/** Mirrors the image proxy's allowlist so covers never load arbitrary URLs. */
export function checkedPoster(value: string): string {
  try {
    const url = new URL(value);
    return value.length <= 2000 &&
      url.protocol === "https:" &&
      /^(?:img\d+\.doubanio\.com|image\.tmdb\.org|(?:m|ia)\.media-amazon\.com)$/.test(
        url.hostname,
      ) &&
      !url.username &&
      !url.password &&
      !url.port &&
      !url.hash &&
      !/[\s\[\]\x00-\x1f]/.test(value)
      ? value
      : "";
  } catch {
    return "";
  }
}

export function posterKey(url: string): string {
  try {
    const parsed = new URL(url);
    if (amazonPoster(url)) return parsed.pathname.split("._", 1)[0];
    return /^img\d+\.doubanio\.com$/.test(parsed.hostname)
      ? parsed.pathname.split("/").at(-1) || url
      : url;
  } catch {
    return url;
  }
}

export function amazonPoster(value: string): string {
  try {
    const url = new URL(value);
    return checkedPoster(value) &&
      /^(m|ia)\.media-amazon\.com$/.test(url.hostname)
      ? value
      : "";
  } catch {
    return "";
  }
}

/** A selected cover overrides IMDb; metadata-description images never do. */
export function effectivePoster(selected: string, imdbDefault: string): string {
  return checkedPoster(selected) || amazonPoster(imdbDefault);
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
