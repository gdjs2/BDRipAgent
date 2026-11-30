import { t as tr } from "./i18n";
import { setPreferences, type Language, type Theme } from "./preferences";
import { usePreferences } from "./usePreferences";
import { Icon } from "./Icon";

export function PreferencesControls({
  compact = false,
}: {
  compact?: boolean;
}) {
  const { language, theme } = usePreferences();
  return (
    <div className={`preferences-controls ${compact ? "compact" : ""}`}>
      <label>
        <span>
          <Icon
            name={
              theme === "system" ? "system" : theme === "dark" ? "moon" : "sun"
            }
          />
          {tr("Appearance")}
        </span>
        <select
          data-preference="theme"
          aria-label={tr("Appearance")}
          value={theme}
          onChange={(event) =>
            setPreferences({ theme: event.target.value as Theme })
          }
        >
          <option value="system">{tr("System")}</option>
          <option value="light">{tr("Light")}</option>
          <option value="dark">{tr("Dark")}</option>
        </select>
      </label>
      <label>
        <span>
          <Icon name="language" />
          {tr("Language")}
        </span>
        <select
          data-preference="language"
          aria-label={tr("Language")}
          value={language}
          onChange={(event) =>
            setPreferences({ language: event.target.value as Language })
          }
        >
          <option value="en" lang="en">
            English
          </option>
          <option value="zh-CN" lang="zh-CN">
            简体中文
          </option>
        </select>
      </label>
    </div>
  );
}
