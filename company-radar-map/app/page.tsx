"use client";
/* eslint-disable @typescript-eslint/no-explicit-any -- 高德 JS API 通过运行时脚本注入，项目未引入其类型包 */

import {
  BriefcaseBusiness,
  Building2,
  Check,
  ChevronLeft,
  ChevronRight,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  Heart,
  KeyRound,
  LocateFixed,
  MapPin,
  Navigation,
  RefreshCw,
  Save,
  Search,
  Server,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Target,
  Trash2,
  UserRound,
  X,
} from "lucide-react";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

type Coordinates = [number, number];
type Company = { id: string; name: string; address: string; type: string; distance?: number; location: Coordinates; tel?: string };
type CompanyAnalysis = { summary: string; industry: string; suitableMajors: string[]; suitableRoles: string[]; highlights: string[]; note: string };
type UserProfile = { major: string; targetDirection: string; resume: string };
type MatchAnalysis = { score: number; level: "高度匹配" | "较为匹配" | "一般匹配" | "匹配较低"; summary: string; strengths: string[]; gaps: string[]; recommendedRoles: string[]; actions: string[]; note: string };
type AppConfig = { key: string; securityCode: string; configured: boolean; hasLicenseServer: boolean; hasServerLlm: boolean };
type LicenseApiResponse = { valid?: boolean; license_token?: string; access_token?: string; message?: string; detail?: string; requests_used?: number; request_limit?: number };
type LlmMode = "server" | "custom" | "license";
type OnboardingTab = "custom" | "license";
type CustomLlmConfig = {
  id: string;
  baseUrl: string;
  apiKey: string;
  model: string;
  fullUrl: boolean;
  displayName: string;
};
type TestResultState = { ok: boolean; message: string } | null;

declare global { interface Window { AMap?: any; _AMapSecurityConfig?: { securityJsCode: string } } }

const FALLBACK_CENTER: Coordinates = [116.397428, 39.90923];
const DEFAULT_RADIUS = 50;
const DEFAULT_ZOOM = 19;
const RANGE_OPTIONS = [100, 200, 500, 1000, 2000] as const;
const MAX_RESULT_PAGES = 20;
const ANALYSIS_CACHE_KEY = "company-map:analysis-cache:v3";
const MATCH_CACHE_KEY = "company-map:match-cache:v2";
const PROFILE_STORAGE_KEY = "company-map:user-profile:v1";
const FAVORITES_STORAGE_KEY = "company-map:favorites:v1";
const DEVICE_ID_STORAGE_KEY = "company-map:device-id:v1";
const LICENSE_TOKEN_STORAGE_KEY = "company-map:license-token:v1";
const API_ACCESS_TOKEN_STORAGE_KEY = "company-map:api-access-token:v1";
const LLM_MODE_STORAGE_KEY = "company-map:llm-mode:v1";
const CUSTOM_LLM_STORAGE_KEY = "company-map:custom-llm:v1";
const CUSTOM_LLM_PROFILES_STORAGE_KEY = "company-map:custom-llm-profiles:v1";
const ANALYSIS_CACHE_TTL = 30 * 24 * 60 * 60 * 1000;
const MAX_DISPLAY_NAME_LENGTH = 64;

const EMPTY_CUSTOM_LLM: CustomLlmConfig = {
  id: "custom-new",
  baseUrl: "",
  apiKey: "",
  model: "",
  fullUrl: false,
  displayName: "",
};

const LLM_PRESETS = [
  { id: "deepseek", label: "DeepSeek", baseUrl: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { id: "openai", label: "OpenAI", baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  { id: "qwen", label: "通义千问 Qwen", baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  { id: "siliconflow", label: "硅基流动 SiliconFlow", baseUrl: "https://api.siliconflow.cn/v1", model: "deepseek-ai/DeepSeek-V3" },
  { id: "kimi", label: "Kimi", baseUrl: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
] as const;

function browserDeviceId() {
  const saved = localStorage.getItem(DEVICE_ID_STORAGE_KEY)?.trim();
  if (saved) return saved;
  const id = globalThis.crypto?.randomUUID?.() || `web-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  localStorage.setItem(DEVICE_ID_STORAGE_KEY, id);
  return id;
}

function isValidHttpUrl(value: string) {
  try {
    const parsed = new URL(value.trim());
    return (parsed.protocol === "http:" || parsed.protocol === "https:") && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

function previewResolvedUrl(rawUrl: string, fullUrl: boolean): string {
  const value = rawUrl.trim();
  if (!isValidHttpUrl(value)) return "";
  if (fullUrl) return value;
  const normalized = value.replace(/\/+$/, "");
  return normalized.endsWith("/chat/completions") ? normalized : `${normalized}/chat/completions`;
}

function isAsciiPrintable(value: string) {
  return /^[\x20-\x7E]*$/.test(value);
}

function isCustomLlmReady(config: CustomLlmConfig) {
  return Boolean(
    config.baseUrl.trim() &&
    config.apiKey.trim() &&
    config.model.trim() &&
    isValidHttpUrl(config.baseUrl),
  );
}

function inferConfigId(config: Partial<CustomLlmConfig>): string {
  if (typeof config.id === "string" && config.id.trim()) return config.id.trim();
  const baseUrl = (config.baseUrl || "").trim().replace(/\/+$/, "");
  const matchedPreset = LLM_PRESETS.find((preset) => preset.baseUrl === baseUrl);
  return matchedPreset ? matchedPreset.id : "custom-default";
}

function normalizeCustomLlm(raw: Partial<CustomLlmConfig> | null | undefined, fallbackId = "custom-new"): CustomLlmConfig {
  if (!raw || typeof raw !== "object") return { ...EMPTY_CUSTOM_LLM, id: fallbackId };
  const baseUrl = typeof raw.baseUrl === "string" ? raw.baseUrl.trim() : "";
  const apiKey = typeof raw.apiKey === "string" ? raw.apiKey.trim() : "";
  const model = typeof raw.model === "string" ? raw.model.trim() : "";
  const fullUrl = Boolean(raw.fullUrl);
  const displayName = typeof raw.displayName === "string" ? raw.displayName.trim().slice(0, MAX_DISPLAY_NAME_LENGTH) : "";
  const id = typeof raw.id === "string" && raw.id.trim()
    ? raw.id.trim()
    : baseUrl
      ? inferConfigId({ baseUrl })
      : fallbackId;
  return { id, baseUrl, apiKey, model, fullUrl, displayName };
}

function validateCustomLlmDraft(draft: CustomLlmConfig): string | null {
  const baseUrl = draft.baseUrl.trim();
  const apiKey = draft.apiKey.trim();
  const model = draft.model.trim();
  const displayName = draft.displayName.trim();
  if (!baseUrl) {
    return draft.fullUrl
      ? "请填写完整请求地址，例如 https://api.example.com/v1/chat/completions"
      : "请填写自定义请求地址，例如 https://api.deepseek.com/v1";
  }
  if (!isValidHttpUrl(baseUrl)) return "请求地址格式无效，请以 http:// 或 https:// 开头，且不能包含用户名或密码";
  if (!model) return "请填写模型 ID，例如 deepseek-chat";
  if (displayName.length > MAX_DISPLAY_NAME_LENGTH) return `模型展示名称不能超过 ${MAX_DISPLAY_NAME_LENGTH} 个字符`;
  if (!apiKey) return "请填写 API 密钥，例如 sk-...";
  if (!isAsciiPrintable(baseUrl) || !isAsciiPrintable(apiKey) || !isAsciiPrintable(model)) {
    return "请求地址、模型 ID 和 API 密钥仅支持英文字符与标准符号，请勿包含中文或特殊字符";
  }
  return null;
}

function readStoredCustomLlm(): CustomLlmConfig {
  try {
    const raw = localStorage.getItem(CUSTOM_LLM_STORAGE_KEY);
    if (!raw) return EMPTY_CUSTOM_LLM;
    const parsed = JSON.parse(raw) as Partial<CustomLlmConfig>;
    return normalizeCustomLlm(parsed, "custom-default");
  } catch {
    return EMPTY_CUSTOM_LLM;
  }
}

function readStoredCustomProfiles(activeFallback?: CustomLlmConfig): CustomLlmConfig[] {
  try {
    const raw = localStorage.getItem(CUSTOM_LLM_PROFILES_STORAGE_KEY);
    const list: CustomLlmConfig[] = [];
    if (raw) {
      const parsed = JSON.parse(raw) as unknown;
      if (Array.isArray(parsed)) {
        for (const item of parsed) {
          if (item && typeof item === "object") {
            const normalized = normalizeCustomLlm(item as Partial<CustomLlmConfig>, `custom-${list.length + 1}`);
            if (isCustomLlmReady(normalized) && !list.some((existing) => existing.id === normalized.id)) {
              list.push(normalized);
            }
          }
        }
      }
    }
    if (activeFallback && isCustomLlmReady(activeFallback) && !list.some((item) => item.id === activeFallback.id)) {
      list.unshift(activeFallback);
    }
    return list;
  } catch {
    return activeFallback && isCustomLlmReady(activeFallback) ? [activeFallback] : [];
  }
}

function readStoredLlmMode(): LlmMode | null {
  const raw = localStorage.getItem(LLM_MODE_STORAGE_KEY)?.trim();
  if (raw === "server" || raw === "custom" || raw === "license") return raw;
  return null;
}

function buildLlmHeaders(
  mode: LlmMode,
  custom: CustomLlmConfig,
  accessToken: string,
  devId: string,
): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-LLM-Mode": mode,
  };
  if (mode === "custom") {
    headers["X-LLM-Base-URL"] = custom.baseUrl.trim();
    headers["X-LLM-API-Key"] = custom.apiKey.trim();
    headers["X-LLM-Model"] = custom.model.trim();
    if (custom.fullUrl) {
      headers["X-LLM-Full-URL"] = "true";
    }
  } else if (mode === "license") {
    headers["X-API-Access-Token"] = accessToken;
    headers["X-Device-ID"] = devId;
  }
  return headers;
}

async function licenseRequest(payload: Record<string, string>) {
  const response = await fetch("/api/license", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    cache: "no-store",
  });
  const data = await response.json() as LicenseApiResponse;
  if (!response.ok) throw new Error(data.detail || data.message || "许可证服务器拒绝了请求");
  return data;
}

function formatDistance(distance?: number) {
  if (typeof distance !== "number") return "附近";
  return distance < 1000 ? `${Math.round(distance)} m` : `${(distance / 1000).toFixed(1)} km`;
}

function formatRadius(radius: number) {
  return radius < 1000 ? `${radius} 米` : `${radius / 1000} 公里`;
}

function isCompanyAnalysis(value: unknown): value is CompanyAnalysis {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<CompanyAnalysis>;
  return typeof item.summary === "string" && typeof item.industry === "string" && Array.isArray(item.suitableMajors) && Array.isArray(item.suitableRoles) && Array.isArray(item.highlights) && typeof item.note === "string";
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const input = document.createElement("textarea");
    input.value = text;
    input.setAttribute("readonly", "");
    input.style.position = "fixed";
    input.style.opacity = "0";
    document.body.appendChild(input);
    input.select();
    document.execCommand("copy");
    input.remove();
  }
}

function isMatchAnalysis(value: unknown): value is MatchAnalysis {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<MatchAnalysis>;
  return Number.isInteger(item.score) && typeof item.summary === "string" && typeof item.level === "string" && Array.isArray(item.strengths) && Array.isArray(item.gaps) && Array.isArray(item.recommendedRoles) && Array.isArray(item.actions) && typeof item.note === "string";
}

function profileFingerprint(profile: UserProfile) {
  const input = `${profile.major.trim()}|${profile.targetDirection.trim()}|${profile.resume.trim()}`;
  let hash = 2166136261;
  for (let index = 0; index < input.length; index += 1) hash = Math.imul(hash ^ input.charCodeAt(index), 16777619);
  return (hash >>> 0).toString(36);
}

function loadAmap(config: AppConfig) {
  if (window.AMap) return Promise.resolve(window.AMap);
  window._AMapSecurityConfig = { securityJsCode: config.securityCode };
  return new Promise<any>((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>("script[data-amap]");
    if (existing) {
      existing.addEventListener("load", () => resolve(window.AMap), { once: true });
      existing.addEventListener("error", () => reject(new Error("高德地图加载失败")), { once: true });
      return;
    }
    const script = document.createElement("script");
    script.dataset.amap = "true";
    script.src = `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(config.key)}&plugin=AMap.Geolocation,AMap.PlaceSearch,AMap.Geocoder,AMap.Scale`;
    script.async = true;
    script.onload = () => resolve(window.AMap);
    script.onerror = () => reject(new Error("高德地图加载失败"));
    document.head.appendChild(script);
  });
}

function normalizePois(pois: any[]): Company[] {
  return (pois || []).filter((poi) => poi?.location).map((poi) => ({
    id: String(poi.id || `${poi.name}-${poi.location}`),
    name: String(poi.name || "未命名公司"),
    address: Array.isArray(poi.address) ? poi.address.join("") : String(poi.address || "暂无详细地址"),
    type: String(poi.type || "公司企业").split(";").slice(-1)[0],
    distance: Number.isFinite(Number(poi.distance)) ? Number(poi.distance) : undefined,
    location: [Number(poi.location.lng), Number(poi.location.lat)],
    tel: Array.isArray(poi.tel) ? poi.tel.join(" / ") : String(poi.tel || ""),
  }));
}

type CustomLlmPanelProps = {
  idPrefix: string;
  draft: CustomLlmConfig;
  selectedConfigId: string;
  savedProfiles: CustomLlmConfig[];
  activeCustomId: string;
  showApiKey: boolean;
  testBusy: boolean;
  submitLabel: string;
  onSelectPreset: (presetId: string) => void;
  onSelectSavedProfile: (profile: CustomLlmConfig) => void;
  onStartNewCustom: () => void;
  onRemoveProfile: (profileId: string) => void;
  onChangeDraft: (next: CustomLlmConfig) => void;
  onToggleShowApiKey: () => void;
  onTest: () => void;
  onReset: () => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
};

function CustomLlmFormPanel({
  idPrefix,
  draft,
  selectedConfigId,
  savedProfiles,
  activeCustomId,
  showApiKey,
  testBusy,
  submitLabel,
  onSelectPreset,
  onSelectSavedProfile,
  onStartNewCustom,
  onRemoveProfile,
  onChangeDraft,
  onToggleShowApiKey,
  onTest,
  onReset,
  onSubmit,
}: CustomLlmPanelProps) {
  const presetIds = new Set<string>(LLM_PRESETS.map((item) => item.id));
  const customOnlyProfiles = savedProfiles.filter((item) => !presetIds.has(item.id));
  const resolvedPreview = previewResolvedUrl(draft.baseUrl, draft.fullUrl);

  return (
    <>
      <div className="preset-row" aria-label="常用接口预设与自定义模型">
        {LLM_PRESETS.map((preset) => {
          const isSaved = savedProfiles.some((item) => item.id === preset.id);
          const isActive = selectedConfigId === preset.id;
          return (
            <button
              key={preset.id}
              type="button"
              className={`preset-chip ${isActive ? "active" : ""}`}
              onClick={() => onSelectPreset(preset.id)}
            >
              {isSaved && <span className="preset-saved-dot" aria-hidden="true" />}
              <span>{preset.label}</span>
            </button>
          );
        })}

        {customOnlyProfiles.map((profile) => {
          const label = profile.displayName.trim() || profile.model.trim() || "自定义模型";
          const isSelected = selectedConfigId === profile.id;
          const isInUse = activeCustomId === profile.id;
          return (
            <span key={profile.id} className={`preset-chip-group ${isSelected ? "active" : ""}`}>
              <button
                type="button"
                className={`preset-chip saved ${isSelected ? "active" : ""}`}
                onClick={() => onSelectSavedProfile(profile)}
                title={`${label}（${profile.model}）`}
              >
                {isInUse && <span className="preset-saved-dot" aria-hidden="true" />}
                <span className="preset-chip-text">{label}</span>
              </button>
              <button
                type="button"
                className="preset-chip-remove"
                onClick={() => onRemoveProfile(profile.id)}
                aria-label={`删除配置 ${label}`}
                title="删除该配置"
              >
                <X size={12} />
              </button>
            </span>
          );
        })}

        <button
          type="button"
          className={`preset-chip add-custom ${selectedConfigId === "custom-new" ? "active" : ""}`}
          onClick={onStartNewCustom}
        >
          + 自定义模型
        </button>
      </div>

      <form className="llm-config-form" onSubmit={onSubmit}>
        <div className="llm-field">
          <div className="field-label-row">
            <span className="field-label"><em className="field-required">*</em>API 格式</span>
          </div>
          <div className="api-format-box">
            <span>OpenAI Chat Completions 格式</span>
          </div>
        </div>

        <div className="llm-field">
          <div className="field-label-row">
            <label htmlFor={`${idPrefix}-base-url`} className="field-label">
              <em className="field-required">*</em>自定义请求地址
            </label>
            <button
              type="button"
              role="switch"
              aria-checked={draft.fullUrl}
              className={`url-switch-control ${draft.fullUrl ? "checked" : ""}`}
              onClick={() => onChangeDraft({ ...draft, fullUrl: !draft.fullUrl })}
            >
              <span className="switch-track" aria-hidden="true"><span className="switch-thumb" /></span>
              <span>完整 URL</span>
            </button>
          </div>
          <input
            id={`${idPrefix}-base-url`}
            type="url"
            value={draft.baseUrl}
            onChange={(event) => onChangeDraft({ ...draft, baseUrl: event.target.value })}
            placeholder={draft.fullUrl ? "https://api.example.com/v1/chat/completions" : "https://api.deepseek.com/v1"}
            autoComplete="off"
            spellCheck={false}
            required
          />
          <p className="field-help">
            关闭时自动补全 <code>/chat/completions</code>，开启时按完整地址直接请求
            {resolvedPreview && (
              <span className="field-help-preview">实际请求：{resolvedPreview}</span>
            )}
          </p>
        </div>

        <div className="llm-field">
          <div className="field-label-row">
            <label htmlFor={`${idPrefix}-model-id`} className="field-label">
              <em className="field-required">*</em>模型 ID
            </label>
          </div>
          <input
            id={`${idPrefix}-model-id`}
            type="text"
            value={draft.model}
            onChange={(event) => onChangeDraft({ ...draft, model: event.target.value })}
            placeholder="deepseek-chat / gpt-4o-mini / qwen-plus"
            autoComplete="off"
            spellCheck={false}
            required
          />
        </div>

        <div className="llm-field">
          <div className="field-label-row">
            <label htmlFor={`${idPrefix}-display-name`} className="field-label">
              模型展示名称<span className="field-optional">（可选）</span>
            </label>
            <span className="field-counter">{draft.displayName.length} / {MAX_DISPLAY_NAME_LENGTH}</span>
          </div>
          <input
            id={`${idPrefix}-display-name`}
            type="text"
            value={draft.displayName}
            maxLength={MAX_DISPLAY_NAME_LENGTH}
            onChange={(event) => onChangeDraft({ ...draft, displayName: event.target.value.slice(0, MAX_DISPLAY_NAME_LENGTH) })}
            placeholder={draft.model.trim() || "默认显示模型 ID"}
            autoComplete="off"
          />
        </div>

        <div className="llm-field">
          <div className="field-label-row">
            <label htmlFor={`${idPrefix}-api-key`} className="field-label">
              <em className="field-required">*</em>API 密钥
            </label>
          </div>
          <div className="password-field">
            <input
              id={`${idPrefix}-api-key`}
              type={showApiKey ? "text" : "password"}
              value={draft.apiKey}
              onChange={(event) => onChangeDraft({ ...draft, apiKey: event.target.value })}
              placeholder="sk-..."
              autoComplete="off"
              spellCheck={false}
              required
            />
            <button
              type="button"
              className="toggle-secret"
              onClick={onToggleShowApiKey}
              aria-label={showApiKey ? "隐藏 API 密钥" : "显示 API 密钥"}
            >
              {showApiKey ? <EyeOff size={15} /> : <Eye size={15} />}
            </button>
          </div>
        </div>

        <p className="test-token-tip">连通性测试会发起一次真实请求，会消耗少量模型 Token</p>

        <div className="llm-form-actions">
          <button
            type="button"
            className="secondary-action"
            disabled={testBusy}
            onClick={onTest}
          >
            {testBusy ? "测试中…" : "测试连接"}
          </button>
          <button
            type="button"
            className="secondary-action"
            disabled={testBusy}
            onClick={onReset}
          >
            重置
          </button>
          <button type="submit" className="primary-action">
            {submitLabel}
          </button>
        </div>
      </form>
    </>
  );
}

export default function Home() {
  const mapContainer = useRef<HTMLDivElement>(null);
  const mapRef = useRef<any>(null);
  const amapRef = useRef<any>(null);
  const markersRef = useRef<any[]>([]);
  const userMarkerRef = useRef<any>(null);
  const searchedLocationMarkerRef = useRef<any>(null);
  const initialPositionRef = useRef<Coordinates | null>(null);
  const searchRadiusRef = useRef(DEFAULT_RADIUS);
  const searchSequenceRef = useRef(0);
  const analysisSequenceRef = useRef(0);
  const matchSequenceRef = useRef(0);
  const mapSearchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const bossNoticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const suppressAutoSearchRef = useRef(false);
  const analysisCache = useRef(new Map<string, CompanyAnalysis>());
  const matchCache = useRef(new Map<string, MatchAnalysis>());
  const selectCompanyRef = useRef<(company: Company) => void>(() => undefined);
  const openCompanyDetailsRef = useRef<(company: Company) => Promise<void>>(async () => undefined);

  const [appConfig, setAppConfig] = useState<AppConfig | null>(null);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [selected, setSelected] = useState<Company | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [analysis, setAnalysis] = useState<CompanyAnalysis | null>(null);
  const [status, setStatus] = useState("正在准备地图…");
  const [error, setError] = useState("");
  const [isLocating, setIsLocating] = useState(true);
  const [isSearching, setIsSearching] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [matchAnalysis, setMatchAnalysis] = useState<MatchAnalysis | null>(null);
  const [isMatching, setIsMatching] = useState(false);
  const [center, setCenter] = useState<Coordinates | null>(null);
  const [userCoordinates, setUserCoordinates] = useState<Coordinates | null>(null);
  const [userAddress, setUserAddress] = useState("正在确认具体位置…");
  const [searchOrigin, setSearchOrigin] = useState("我的位置");
  const [searchRadius, setSearchRadius] = useState(DEFAULT_RADIUS);
  const [placeQuery, setPlaceQuery] = useState("");
  const [isPlaceSearching, setIsPlaceSearching] = useState(false);
  const [mobileListOpen, setMobileListOpen] = useState(false);
  const [isMapReady, setIsMapReady] = useState(false);
  const [profile, setProfile] = useState<UserProfile>({ major: "", targetDirection: "", resume: "" });
  const [profileDraft, setProfileDraft] = useState<UserProfile>({ major: "", targetDirection: "", resume: "" });
  const [profileOpen, setProfileOpen] = useState(false);
  const [favorites, setFavorites] = useState<Company[]>([]);
  const [favoritesOpen, setFavoritesOpen] = useState(false);
  const [bossNotice, setBossNotice] = useState("");

  const [deviceId, setDeviceId] = useState("");
  const [apiAccessToken, setApiAccessToken] = useState("");
  const [licenseReady, setLicenseReady] = useState(false);
  const [apiReady, setApiReady] = useState(false);
  const [appReady, setAppReady] = useState(false);
  const [activationChecking, setActivationChecking] = useState(true);
  const [activationBusy, setActivationBusy] = useState(false);
  const [productCode, setProductCode] = useState("");
  const [activationMessage, setActivationMessage] = useState("");
  const [apiUsageMessage, setApiUsageMessage] = useState("");

  const [activeMode, setActiveMode] = useState<LlmMode>("custom");
  const [onboardingTab, setOnboardingTab] = useState<OnboardingTab>("custom");
  const [customLlm, setCustomLlm] = useState<CustomLlmConfig>(EMPTY_CUSTOM_LLM);
  const [customDraft, setCustomDraft] = useState<CustomLlmConfig>(EMPTY_CUSTOM_LLM);
  const [savedCustomProfiles, setSavedCustomProfiles] = useState<CustomLlmConfig[]>([]);
  const [selectedConfigId, setSelectedConfigId] = useState<string>("deepseek");
  const [showApiKey, setShowApiKey] = useState(false);
  const [aiSettingsOpen, setAiSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<LlmMode>("custom");
  const [testBusy, setTestBusy] = useState(false);
  const [testResult, setTestResult] = useState<TestResultState>(null);

  useEffect(() => {
    let disposed = false;

    async function verifySavedLicense(currentDeviceId: string, savedLicenseToken: string, savedApiToken: string) {
      try {
        const verifyResult = await licenseRequest({
          action: "verify",
          deviceId: currentDeviceId,
          licenseToken: savedLicenseToken,
        });
        if (disposed) return false;
        setLicenseReady(true);
        const latestApiToken = verifyResult.access_token || savedApiToken;
        if (verifyResult.access_token) {
          localStorage.setItem(API_ACCESS_TOKEN_STORAGE_KEY, verifyResult.access_token);
          setApiAccessToken(verifyResult.access_token);
        }
        if (!latestApiToken) return false;
        const result = await licenseRequest({
          action: "api-status",
          deviceId: currentDeviceId,
          accessToken: latestApiToken,
        });
        if (disposed) return false;
        const remaining = Math.max(0, Number(result.request_limit || 0) - Number(result.requests_used || 0));
        if (remaining <= 0) {
          localStorage.removeItem(API_ACCESS_TOKEN_STORAGE_KEY);
          setApiAccessToken("");
          setApiReady(false);
          setActivationMessage("AI 使用次数已用完，请输入新的 CMAP 激活码");
          return false;
        }
        setApiReady(true);
        setApiUsageMessage(`平台 AI 已激活，剩余 ${remaining} 次`);
        return true;
      } catch (reason) {
        localStorage.removeItem(LICENSE_TOKEN_STORAGE_KEY);
        localStorage.removeItem(API_ACCESS_TOKEN_STORAGE_KEY);
        if (!disposed) {
          setLicenseReady(false);
          setApiReady(false);
          setApiAccessToken("");
          setActivationMessage(reason instanceof Error ? reason.message : "产品许可证无效");
        }
        return false;
      }
    }

    async function initializeApp() {
      const currentDeviceId = browserDeviceId();
      const savedLicenseToken = localStorage.getItem(LICENSE_TOKEN_STORAGE_KEY)?.trim() || "";
      const savedApiToken = localStorage.getItem(API_ACCESS_TOKEN_STORAGE_KEY)?.trim() || "";
      const savedMode = readStoredLlmMode();
      const savedCustom = readStoredCustomLlm();
      const storedProfiles = readStoredCustomProfiles(savedCustom);
      const initialDraft = isCustomLlmReady(savedCustom)
        ? savedCustom
        : storedProfiles[0] ?? {
            id: LLM_PRESETS[0].id,
            baseUrl: LLM_PRESETS[0].baseUrl,
            apiKey: "",
            model: LLM_PRESETS[0].model,
            fullUrl: false,
            displayName: "",
          };

      if (disposed) return;
      setDeviceId(currentDeviceId);
      setApiAccessToken(savedApiToken);
      setCustomLlm(savedCustom);
      setCustomDraft(initialDraft);
      setSavedCustomProfiles(storedProfiles);
      setSelectedConfigId(initialDraft.id || "custom-new");

      let config: AppConfig;
      try {
        const response = await fetch("/api/config", { cache: "no-store" });
        if (!response.ok) throw new Error("配置加载失败");
        config = (await response.json()) as AppConfig;
      } catch {
        if (!disposed) {
          setActivationMessage("无法连接服务获取配置，请刷新页面重试");
          setActivationChecking(false);
        }
        return;
      }

      if (disposed) return;
      setAppConfig(config);

      const hasCustom = isCustomLlmReady(savedCustom);

      if (savedMode === "custom" && hasCustom) {
        setActiveMode("custom");
        setSettingsTab("custom");
        setAppReady(true);
        setActivationChecking(false);
        if (savedLicenseToken && config.hasLicenseServer) {
          void verifySavedLicense(currentDeviceId, savedLicenseToken, savedApiToken);
        }
        return;
      }

      if (config.hasServerLlm && (savedMode === "server" || !savedMode)) {
        setActiveMode("server");
        setSettingsTab("server");
        setAppReady(true);
        setActivationChecking(false);
        if (savedLicenseToken && config.hasLicenseServer) {
          void verifySavedLicense(currentDeviceId, savedLicenseToken, savedApiToken);
        }
        return;
      }

      if (savedMode === "license" && config.hasLicenseServer && savedLicenseToken) {
        const ok = await verifySavedLicense(currentDeviceId, savedLicenseToken, savedApiToken);
        if (disposed) return;
        if (ok) {
          setActiveMode("license");
          setSettingsTab("license");
          setAppReady(true);
          setActivationChecking(false);
          return;
        }
        setOnboardingTab("license");
        setActivationChecking(false);
        return;
      }

      if (!savedMode && hasCustom) {
        setActiveMode("custom");
        setSettingsTab("custom");
        setAppReady(true);
        setActivationChecking(false);
        return;
      }

      if (!savedMode && config.hasLicenseServer && savedLicenseToken) {
        const ok = await verifySavedLicense(currentDeviceId, savedLicenseToken, savedApiToken);
        if (disposed) return;
        if (ok) {
          setActiveMode("license");
          setSettingsTab("license");
          setAppReady(true);
          setActivationChecking(false);
          return;
        }
        setOnboardingTab("license");
        setActivationChecking(false);
        return;
      }

      setOnboardingTab(config.hasLicenseServer ? "license" : "custom");
      setSettingsTab(config.hasServerLlm ? "server" : "custom");
      setActivationChecking(false);
    }

    void initializeApp();
    return () => { disposed = true; };
  }, []);

  const activateProduct = useCallback(async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!deviceId || !productCode.trim()) return;
    setActivationBusy(true);
    setActivationMessage("");
    setTestResult(null);
    try {
      const result = await licenseRequest({ action: "activate", deviceId, code: productCode.trim() });
      const token = result.license_token || "";
      const accessToken = result.access_token || "";
      if (!token || !accessToken) throw new Error("服务器未签发完整使用权限");
      localStorage.setItem(LICENSE_TOKEN_STORAGE_KEY, token);
      localStorage.setItem(API_ACCESS_TOKEN_STORAGE_KEY, accessToken);
      localStorage.setItem(LLM_MODE_STORAGE_KEY, "license");
      setLicenseReady(true);
      setApiAccessToken(accessToken);
      setApiReady(true);
      setActiveMode("license");
      setSettingsTab("license");
      setAppReady(true);
      setProductCode("");
      const remaining = Math.max(0, Number(result.request_limit || 0) - Number(result.requests_used || 0));
      setApiUsageMessage(`平台 AI 已激活，剩余 ${remaining} 次`);
      setActivationMessage(result.message || "激活成功，已切换到平台激活码模式");
    } catch (reason) {
      setActivationMessage(reason instanceof Error ? reason.message : "产品激活失败");
    } finally {
      setActivationBusy(false);
    }
  }, [deviceId, productCode]);

  const refreshLicenseStatus = useCallback(async () => {
    if (!deviceId || !apiAccessToken) return;
    setActivationBusy(true);
    setActivationMessage("");
    try {
      const result = await licenseRequest({ action: "api-status", deviceId, accessToken: apiAccessToken });
      const remaining = Math.max(0, Number(result.request_limit || 0) - Number(result.requests_used || 0));
      if (remaining <= 0) {
        localStorage.removeItem(API_ACCESS_TOKEN_STORAGE_KEY);
        setApiAccessToken("");
        setApiReady(false);
        setApiUsageMessage("平台 AI 剩余次数为 0");
        setActivationMessage("AI 使用次数已用完，请输入新的 CMAP 激活码");
      } else {
        setApiReady(true);
        setApiUsageMessage(`平台 AI 已激活，剩余 ${remaining} 次`);
        setActivationMessage("状态已刷新");
      }
    } catch (reason) {
      setActivationMessage(reason instanceof Error ? reason.message : "刷新平台状态失败");
    } finally {
      setActivationBusy(false);
    }
  }, [apiAccessToken, deviceId]);

  const testLlmConnection = useCallback(async (targetMode: LlmMode, draftOverride?: CustomLlmConfig) => {
    const draft = draftOverride ?? customDraft;
    if (targetMode === "custom") {
      const validationError = validateCustomLlmDraft(draft);
      if (validationError) {
        setTestResult({ ok: false, message: validationError });
        return;
      }
    }
    setTestBusy(true);
    setTestResult(null);
    try {
      const response = await fetch("/api/test-llm", {
        method: "POST",
        headers: buildLlmHeaders(targetMode, draft, apiAccessToken, deviceId),
        body: targetMode === "custom" ? JSON.stringify({ fullUrl: draft.fullUrl }) : undefined,
        cache: "no-store",
      });
      const data = (await response.json()) as { ok?: boolean; error?: string; model?: string; latencyMs?: number };
      if (!response.ok || !data.ok) {
        setTestResult({ ok: false, message: data.error || "连接测试失败，请检查配置" });
        return;
      }
      setTestResult({
        ok: true,
        message: `连接成功 · 模型 ${data.model || "默认"}（${data.latencyMs ?? 0} ms）`,
      });
    } catch {
      setTestResult({ ok: false, message: "连接测试请求失败，请检查网络状态" });
    } finally {
      setTestBusy(false);
    }
  }, [apiAccessToken, customDraft, deviceId]);

  const selectPresetConfig = useCallback((presetId: string) => {
    const preset = LLM_PRESETS.find((item) => item.id === presetId);
    if (!preset) return;
    const saved = savedCustomProfiles.find((item) => item.id === preset.id);
    if (saved) {
      setCustomDraft(saved);
    } else {
      const currentIsSaved = savedCustomProfiles.some((item) => item.id === selectedConfigId);
      setCustomDraft({
        id: preset.id,
        baseUrl: preset.baseUrl,
        apiKey: currentIsSaved ? "" : customDraft.apiKey,
        model: preset.model,
        fullUrl: false,
        displayName: "",
      });
    }
    setSelectedConfigId(preset.id);
    setTestResult(null);
  }, [customDraft.apiKey, savedCustomProfiles, selectedConfigId]);

  const selectSavedCustomProfile = useCallback((profileToLoad: CustomLlmConfig) => {
    setCustomDraft(profileToLoad);
    setSelectedConfigId(profileToLoad.id);
    setTestResult(null);
  }, []);

  const startNewCustomModel = useCallback(() => {
    setCustomDraft({ ...EMPTY_CUSTOM_LLM, id: "custom-new" });
    setSelectedConfigId("custom-new");
    setTestResult(null);
  }, []);

  const resetCustomDraft = useCallback(() => {
    const preset = LLM_PRESETS.find((item) => item.id === selectedConfigId);
    if (preset) {
      setCustomDraft({
        id: preset.id,
        baseUrl: preset.baseUrl,
        apiKey: "",
        model: preset.model,
        fullUrl: false,
        displayName: "",
      });
    } else {
      setCustomDraft({
        ...EMPTY_CUSTOM_LLM,
        id: selectedConfigId === "custom-new" ? "custom-new" : selectedConfigId,
      });
    }
    setTestResult(null);
  }, [selectedConfigId]);

  const saveCustomConfig = useCallback((event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault();
    const validationError = validateCustomLlmDraft(customDraft);
    if (validationError) {
      setTestResult({ ok: false, message: validationError });
      return;
    }
    const targetId =
      selectedConfigId === "custom-new" || !selectedConfigId
        ? `custom-${Date.now().toString(36)}`
        : selectedConfigId;
    const normalized: CustomLlmConfig = {
      id: targetId,
      baseUrl: customDraft.baseUrl.trim(),
      apiKey: customDraft.apiKey.trim(),
      model: customDraft.model.trim(),
      fullUrl: Boolean(customDraft.fullUrl),
      displayName: customDraft.displayName.trim().slice(0, MAX_DISPLAY_NAME_LENGTH),
    };
    const nextProfiles = [
      normalized,
      ...savedCustomProfiles.filter((item) => item.id !== normalized.id),
    ];
    try {
      localStorage.setItem(CUSTOM_LLM_STORAGE_KEY, JSON.stringify(normalized));
      localStorage.setItem(CUSTOM_LLM_PROFILES_STORAGE_KEY, JSON.stringify(nextProfiles));
      localStorage.setItem(LLM_MODE_STORAGE_KEY, "custom");
    } catch { /* 浏览器禁用存储时仅保留当前会话 */ }
    setSavedCustomProfiles(nextProfiles);
    setCustomLlm(normalized);
    setCustomDraft(normalized);
    setSelectedConfigId(normalized.id);
    setActiveMode("custom");
    setSettingsTab("custom");
    setAppReady(true);
    setTestResult({ ok: true, message: "自定义模型已保存并启用" });
  }, [customDraft, savedCustomProfiles, selectedConfigId]);

  const removeCustomProfile = useCallback((profileId: string) => {
    const nextProfiles = savedCustomProfiles.filter((item) => item.id !== profileId);
    setSavedCustomProfiles(nextProfiles);
    try {
      localStorage.setItem(CUSTOM_LLM_PROFILES_STORAGE_KEY, JSON.stringify(nextProfiles));
    } catch { /* 忽略存储异常 */ }

    if (selectedConfigId === profileId) {
      startNewCustomModel();
    }

    if (customLlm.id === profileId) {
      const fallbackProfile = nextProfiles[0];
      if (fallbackProfile) {
        try {
          localStorage.setItem(CUSTOM_LLM_STORAGE_KEY, JSON.stringify(fallbackProfile));
        } catch { /* 忽略 */ }
        setCustomLlm(fallbackProfile);
        setCustomDraft(fallbackProfile);
        setSelectedConfigId(fallbackProfile.id);
        setTestResult({ ok: true, message: `已删除配置，已切换到「${fallbackProfile.displayName || fallbackProfile.model}」` });
      } else {
        try { localStorage.removeItem(CUSTOM_LLM_STORAGE_KEY); } catch { /* 忽略 */ }
        setCustomLlm(EMPTY_CUSTOM_LLM);
        if (activeMode === "custom") {
          if (appConfig?.hasServerLlm) {
            try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "server"); } catch { /* 忽略 */ }
            setActiveMode("server");
            setSettingsTab("server");
            setTestResult({ ok: true, message: "已清除自定义模型，已切换回服务端默认模型" });
          } else if (licenseReady && apiReady) {
            try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "license"); } catch { /* 忽略 */ }
            setActiveMode("license");
            setSettingsTab("license");
            setTestResult({ ok: true, message: "已清除自定义模型，已切换为平台激活码模式" });
          } else {
            try { localStorage.removeItem(LLM_MODE_STORAGE_KEY); } catch { /* 忽略 */ }
            setAiSettingsOpen(false);
            setAppReady(false);
            setOnboardingTab("custom");
            setActivationMessage("已清除自定义模型配置，请重新配置后继续使用。");
          }
        }
      }
    }
  }, [activeMode, apiReady, appConfig?.hasServerLlm, customLlm.id, licenseReady, savedCustomProfiles, selectedConfigId, startNewCustomModel]);

  const clearCustomConfig = useCallback(() => {
    const nextProfiles = customLlm.id
      ? savedCustomProfiles.filter((item) => item.id !== customLlm.id)
      : [];
    try {
      localStorage.removeItem(CUSTOM_LLM_STORAGE_KEY);
      localStorage.setItem(CUSTOM_LLM_PROFILES_STORAGE_KEY, JSON.stringify(nextProfiles));
    } catch { /* 忽略存储异常 */ }
    setSavedCustomProfiles(nextProfiles);
    setCustomLlm(EMPTY_CUSTOM_LLM);
    startNewCustomModel();
    setTestResult(null);

    if (activeMode === "custom") {
      if (appConfig?.hasServerLlm) {
        try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "server"); } catch { /* 忽略 */ }
        setActiveMode("server");
        setSettingsTab("server");
        setTestResult({ ok: true, message: "已清除自定义模型，已切换回服务端默认模型" });
      } else if (licenseReady && apiReady) {
        try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "license"); } catch { /* 忽略 */ }
        setActiveMode("license");
        setSettingsTab("license");
        setTestResult({ ok: true, message: "已清除自定义模型，已切换为平台激活码模式" });
      } else {
        try { localStorage.removeItem(LLM_MODE_STORAGE_KEY); } catch { /* 忽略 */ }
        setAiSettingsOpen(false);
        setAppReady(false);
        setOnboardingTab("custom");
        setActivationMessage("已清除自定义模型配置，请重新配置后继续使用。");
      }
    }
  }, [activeMode, apiReady, appConfig?.hasServerLlm, customLlm.id, licenseReady, savedCustomProfiles, startNewCustomModel]);

  const clearLicenseCredentials = useCallback(() => {
    try {
      localStorage.removeItem(LICENSE_TOKEN_STORAGE_KEY);
      localStorage.removeItem(API_ACCESS_TOKEN_STORAGE_KEY);
    } catch { /* 忽略 */ }
    setLicenseReady(false);
    setApiReady(false);
    setApiAccessToken("");
    setApiUsageMessage("");
    setActivationMessage("已清除本机平台激活信息");

    if (activeMode === "license") {
      if (appConfig?.hasServerLlm) {
        try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "server"); } catch { /* 忽略 */ }
        setActiveMode("server");
        setSettingsTab("server");
      } else if (isCustomLlmReady(customLlm)) {
        try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "custom"); } catch { /* 忽略 */ }
        setActiveMode("custom");
        setSettingsTab("custom");
      } else {
        try { localStorage.removeItem(LLM_MODE_STORAGE_KEY); } catch { /* 忽略 */ }
        setAiSettingsOpen(false);
        setAppReady(false);
        setOnboardingTab("custom");
      }
    }
  }, [activeMode, appConfig?.hasServerLlm, customLlm]);

  const applyServerMode = useCallback(() => {
    if (!appConfig?.hasServerLlm) return;
    try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "server"); } catch { /* 忽略 */ }
    setActiveMode("server");
    setSettingsTab("server");
    setAppReady(true);
    setTestResult({ ok: true, message: "已切换到服务端默认 AI 配置" });
  }, [appConfig?.hasServerLlm]);

  const applyLicenseMode = useCallback(() => {
    if (!licenseReady || !apiReady) return;
    try { localStorage.setItem(LLM_MODE_STORAGE_KEY, "license"); } catch { /* 忽略 */ }
    setActiveMode("license");
    setSettingsTab("license");
    setAppReady(true);
    setTestResult({ ok: true, message: "已切换到 CMAP 平台激活码模式" });
  }, [apiReady, licenseReady]);

  const openAiSettings = useCallback(() => {
    setProfileOpen(false);
    setFavoritesOpen(false);
    setSettingsTab(activeMode);
    if (isCustomLlmReady(customLlm)) {
      setCustomDraft(customLlm);
      setSelectedConfigId(customLlm.id || inferConfigId(customLlm));
    } else if (savedCustomProfiles[0]) {
      setCustomDraft(savedCustomProfiles[0]);
      setSelectedConfigId(savedCustomProfiles[0].id);
    } else {
      setCustomDraft({
        id: LLM_PRESETS[0].id,
        baseUrl: LLM_PRESETS[0].baseUrl,
        apiKey: "",
        model: LLM_PRESETS[0].model,
        fullUrl: false,
        displayName: "",
      });
      setSelectedConfigId(LLM_PRESETS[0].id);
    }
    setTestResult(null);
    setAiSettingsOpen(true);
  }, [activeMode, customLlm, savedCustomProfiles]);

  const renderMarkers = useCallback((items: Company[]) => {
    const map = mapRef.current;
    const AMap = amapRef.current;
    if (!map || !AMap) return;
    map.remove(markersRef.current);
    markersRef.current = items.map((company, index) => {
      const content = document.createElement("button");
      content.className = "company-marker";
      content.setAttribute("aria-label", `查看 ${company.name}`);
      const number = document.createElement("span");
      number.className = "marker-number";
      number.textContent = String(index + 1);
      const label = document.createElement("strong");
      label.className = "marker-label";
      label.setAttribute("aria-hidden", "true");
      label.textContent = company.name;
      content.appendChild(number);
      content.appendChild(label);
      const marker = new AMap.Marker({ position: company.location, anchor: "bottom-center", content, zIndex: 120 - index });
      marker.__companyId = company.id;
      marker.__content = content;
      marker.__defaultZIndex = 120 - index;
      marker.on("click", () => selectCompanyRef.current(company));
      map.add(marker);
      return marker;
    });
  }, []);

  const resolveAddress = useCallback((point: Coordinates) => {
    const AMap = amapRef.current;
    if (!AMap) return;
    const geocoder = new AMap.Geocoder({ radius: 500, extensions: "all" });
    geocoder.getAddress(point, (geoStatus: string, result: any) => {
      if (geoStatus === "complete" && result?.regeocode?.formattedAddress) {
        setUserAddress(result.regeocode.formattedAddress);
      } else {
        setUserAddress(`经度 ${point[0].toFixed(6)}，纬度 ${point[1].toFixed(6)}`);
      }
    });
  }, []);

  const searchCompanies = useCallback((point: Coordinates, radius = searchRadiusRef.current, origin = "地图中心") => {
    const AMap = amapRef.current;
    if (!AMap) return;
    const requestId = ++searchSequenceRef.current;
    matchSequenceRef.current += 1;
    setSelected(null); setDetailOpen(false); setAnalysis(null); setMatchAnalysis(null); setIsMatching(false);
    setCenter(point); setSearchOrigin(origin); setIsSearching(true); setError(""); setStatus(`正在搜索 ${formatRadius(radius)}内的公司…`);
    const collected: any[] = [];

    const finish = (totalCount: number) => {
      if (requestId !== searchSequenceRef.current) return;
      const uniqueItems = normalizePois(collected).filter((company, index, list) => list.findIndex((item) => item.id === company.id) === index);
      setIsSearching(false); setCompanies(uniqueItems); renderMarkers(uniqueItems);
      if (!uniqueItems.length) {
        setStatus("当前范围暂未找到公司"); setError(`在${formatRadius(radius)}范围内没有检索到公司，可以扩大范围或拖动地图。`); return;
      }
      const capped = totalCount > uniqueItems.length;
      setStatus(capped ? `共 ${totalCount} 家，已显示最近 ${uniqueItems.length} 家` : `已找到 ${uniqueItems.length} 家附近公司`);
    };

    const fetchPage = (pageIndex: number, pageCount = 1, totalCount = 0) => {
      const search = new AMap.PlaceSearch({ pageSize: 50, pageIndex, extensions: "all", type: "公司企业" });
      search.searchNearBy("公司", point, radius, (searchStatus: string, result: any) => {
        if (requestId !== searchSequenceRef.current) return;
        const pois = result?.poiList?.pois || [];
        if (searchStatus !== "complete" || !pois.length) { finish(totalCount); return; }
        collected.push(...pois);
        const count = pageIndex === 1 ? Number(result.poiList.count || pois.length) : totalCount;
        const pages = pageIndex === 1 ? Math.min(Math.ceil(count / 50), MAX_RESULT_PAGES) : pageCount;
        if (pageIndex < pages) fetchPage(pageIndex + 1, pages, count);
        else finish(count);
      });
    };
    fetchPage(1);
  }, [renderMarkers]);

  const locate = useCallback(() => {
    const AMap = amapRef.current;
    const map = mapRef.current;
    if (!AMap || !map) return;
    setIsLocating(true); setError(""); setStatus("正在获取你的位置…");
    const geolocation = new AMap.Geolocation({ enableHighAccuracy: true, timeout: 12000, zoomToAccuracy: true, showMarker: false, showCircle: true });
    geolocation.getCurrentPosition((geoStatus: string, result: any) => {
      setIsLocating(false);
      if (geoStatus === "complete" && result?.position) {
        const point: Coordinates = [result.position.lng, result.position.lat];
        initialPositionRef.current = point;
        setUserCoordinates(point);
        suppressAutoSearchRef.current = true;
        map.setZoomAndCenter(DEFAULT_ZOOM, point);
        if (userMarkerRef.current) map.remove(userMarkerRef.current);
        userMarkerRef.current = new AMap.Marker({ position: point, zIndex: 200, anchor: "center", content: '<div class="user-location"><i></i></div>' });
        searchRadiusRef.current = DEFAULT_RADIUS; setSearchRadius(DEFAULT_RADIUS);
        map.add(userMarkerRef.current); resolveAddress(point); searchCompanies(point, DEFAULT_RADIUS, "我的位置"); return;
      }
      setUserAddress("未能获得精确位置");
      suppressAutoSearchRef.current = true;
      map.setZoomAndCenter(13, FALLBACK_CENTER);
      setError("未能获得精确位置，已展示默认区域。请允许定位后重试。"); searchCompanies(FALLBACK_CENTER, DEFAULT_RADIUS, "默认区域");
    });
  }, [resolveAddress, searchCompanies]);

  const returnToUserLocation = useCallback(() => {
    const point = initialPositionRef.current;
    const map = mapRef.current;
    if (!point || !map) return;
    searchRadiusRef.current = DEFAULT_RADIUS; setSearchRadius(DEFAULT_RADIUS);
    if (searchedLocationMarkerRef.current) { map.remove(searchedLocationMarkerRef.current); searchedLocationMarkerRef.current = null; }
    suppressAutoSearchRef.current = true;
    map.setZoomAndCenter(DEFAULT_ZOOM, point);
    searchCompanies(point, DEFAULT_RADIUS, "我的位置");
  }, [searchCompanies]);

  const changeSearchRadius = useCallback((radius: number) => {
    const map = mapRef.current;
    if (!map) return;
    searchRadiusRef.current = radius;
    setSearchRadius(radius);
    const mapCenter = map.getCenter();
    const point: Coordinates = [mapCenter.lng, mapCenter.lat];
    const zoomByRadius: Record<number, number> = { 50: 19, 100: 18, 200: 17, 500: 16, 1000: 15, 2000: 14 };
    suppressAutoSearchRef.current = true;
    map.setZoomAndCenter(zoomByRadius[radius] || 16, point);
    searchCompanies(point, radius, "地图中心");
  }, [searchCompanies]);

  const searchPlace = useCallback((event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const keyword = placeQuery.trim();
    const AMap = amapRef.current;
    const map = mapRef.current;
    if (!keyword || !AMap || !map) return;
    setIsPlaceSearching(true); setError(""); setStatus(`正在查找“${keyword}”…`);
    const placeSearch = new AMap.PlaceSearch({ pageSize: 1, pageIndex: 1, extensions: "all" });
    placeSearch.search(keyword, (placeStatus: string, result: any) => {
      setIsPlaceSearching(false);
      const place = result?.poiList?.pois?.[0];
      if (placeStatus !== "complete" || !place?.location) {
        setStatus("没有找到这个地点"); setError("请尝试输入更完整的地点名称，例如城市、街道或建筑名称。"); return;
      }
      const point: Coordinates = [Number(place.location.lng), Number(place.location.lat)];
      const placeName = String(place.name || keyword);
      searchRadiusRef.current = DEFAULT_RADIUS; setSearchRadius(DEFAULT_RADIUS);
      suppressAutoSearchRef.current = true;
      map.setZoomAndCenter(DEFAULT_ZOOM, point);
      if (searchedLocationMarkerRef.current) map.remove(searchedLocationMarkerRef.current);
      searchedLocationMarkerRef.current = new AMap.Marker({
        position: point,
        anchor: "bottom-center",
        zIndex: 190,
        content: '<div class="searched-location-marker"><i></i></div>',
      });
      map.add(searchedLocationMarkerRef.current);
      searchCompanies(point, DEFAULT_RADIUS, placeName);
    });
  }, [placeQuery, searchCompanies]);

  const scheduleMapSearch = useCallback(() => {
    if (mapSearchTimerRef.current) clearTimeout(mapSearchTimerRef.current);
    mapSearchTimerRef.current = setTimeout(() => {
      if (suppressAutoSearchRef.current) {
        suppressAutoSearchRef.current = false;
        return;
      }
      const map = mapRef.current;
      if (!map) return;
      const mapCenter = map.getCenter();
      searchCompanies([mapCenter.lng, mapCenter.lat], searchRadiusRef.current, "地图中心");
    }, 650);
  }, [searchCompanies]);

  const setActiveMarker = useCallback((companyId: string | null) => {
    markersRef.current.forEach((marker) => {
      const active = marker.__companyId === companyId;
      marker.__content?.classList.toggle("active", active);
      marker.setzIndex?.(active ? 300 : marker.__defaultZIndex);
    });
  }, []);

  const selectCompany = useCallback((company: Company) => {
    analysisSequenceRef.current += 1;
    matchSequenceRef.current += 1;
    setSelected(company); setDetailOpen(false); setMobileListOpen(false); setAnalysis(null); setIsAnalyzing(false); setMatchAnalysis(null); setIsMatching(false); setActiveMarker(company.id);
    suppressAutoSearchRef.current = true;
    mapRef.current?.panTo(company.location);
  }, [setActiveMarker]);

  const closeCompanyPreview = useCallback(() => {
    analysisSequenceRef.current += 1;
    matchSequenceRef.current += 1;
    setSelected(null); setDetailOpen(false); setAnalysis(null); setIsAnalyzing(false); setMatchAnalysis(null); setIsMatching(false); setActiveMarker(null);
  }, [setActiveMarker]);

  const openCompanyDetails = useCallback(async (company: Company) => {
    const requestId = ++analysisSequenceRef.current;
    setDetailOpen(true); setAnalysis(null); setIsAnalyzing(false);
    const cached = analysisCache.current.get(company.id);
    if (cached) { setAnalysis(cached); return; }
    setIsAnalyzing(true);
    try {
      const response = await fetch("/api/analyze-company", {
        method: "POST",
        headers: buildLlmHeaders(activeMode, customLlm, apiAccessToken, deviceId),
        body: JSON.stringify(company),
      });
      const data: unknown = await response.json();
      if ((response.status === 401 || response.status === 429) && activeMode === "license") {
        localStorage.removeItem(API_ACCESS_TOKEN_STORAGE_KEY);
        setApiReady(false);
        setApiAccessToken("");
        setAppReady(false);
        setOnboardingTab("license");
        setActivationMessage(
          typeof data === "object" && data && "error" in data
            ? String(data.error)
            : "平台 AI 使用权限已失效或次数已用完，请重新激活。",
        );
      }
      if (!response.ok) throw new Error(typeof data === "object" && data && "error" in data ? String(data.error) : "分析失败");
      if (!isCompanyAnalysis(data)) throw new Error("分析结果格式异常");
      analysisCache.current.set(company.id, data);
      if (requestId === analysisSequenceRef.current) setAnalysis(data);
      try {
        const raw = localStorage.getItem(ANALYSIS_CACHE_KEY);
        const saved = raw ? JSON.parse(raw) : {};
        saved[company.id] = { analysis: data, cachedAt: Date.now() };
        localStorage.setItem(ANALYSIS_CACHE_KEY, JSON.stringify(saved));
      } catch { /* 本地缓存不可用时仍保留当前会话缓存 */ }
    } catch (reason) {
      const fallbackNote =
        activeMode === "custom"
          ? "请点击左下角「AI 设置」检查 Base URL、API Key、模型名称或账户额度后重试。"
          : activeMode === "server"
            ? "服务端 AI 调用异常，请稍后重试或在左下角「AI 设置」中切换为自定义模型。"
            : "请确认平台 AI 使用权限仍然有效。";
      if (requestId === analysisSequenceRef.current) {
        setAnalysis({
          summary: reason instanceof Error ? reason.message : "暂时无法完成分析，请稍后再试。",
          industry: "分析未完成",
          suitableMajors: [],
          suitableRoles: [],
          highlights: [],
          note: fallbackNote,
        });
      }
    } finally {
      if (requestId === analysisSequenceRef.current) setIsAnalyzing(false);
    }
  }, [activeMode, apiAccessToken, customLlm, deviceId]);

  useEffect(() => { selectCompanyRef.current = selectCompany; }, [selectCompany]);
  useEffect(() => { openCompanyDetailsRef.current = openCompanyDetails; }, [openCompanyDetails]);

  const openProfileEditor = useCallback(() => {
    setProfileDraft(profile); setFavoritesOpen(false); setAiSettingsOpen(false); setProfileOpen(true);
  }, [profile]);

  const saveProfile = useCallback((event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextProfile = { major: profileDraft.major.trim(), targetDirection: profileDraft.targetDirection.trim(), resume: profileDraft.resume.trim() };
    setProfile(nextProfile); setProfileOpen(false); setMatchAnalysis(null);
    try { localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(nextProfile)); } catch { /* 浏览器禁用存储时仅保留当前会话 */ }
  }, [profileDraft]);

  const toggleFavorite = useCallback((company: Company) => {
    setFavorites((current) => {
      const exists = current.some((item) => item.id === company.id);
      const next = exists ? current.filter((item) => item.id !== company.id) : [company, ...current];
      try { localStorage.setItem(FAVORITES_STORAGE_KEY, JSON.stringify(next)); } catch { /* 浏览器禁用存储时仅保留当前会话 */ }
      return next;
    });
  }, []);

  const openBossZhipin = useCallback((companyName: string) => {
    void copyText(companyName);
    setBossNotice("点击直达 BOSS 直聘，公司名已帮你复制，直接粘贴搜索即可");
    if (bossNoticeTimerRef.current) clearTimeout(bossNoticeTimerRef.current);
    bossNoticeTimerRef.current = setTimeout(() => setBossNotice(""), 3600);

    const openInNewPage = (url: string) => {
      const link = document.createElement("a");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      document.body.appendChild(link);
      link.click();
      link.remove();
    };

    const isMobile = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)
      || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (!isMobile) {
      openInNewPage("https://www.zhipin.com/gongsi/");
      return;
    }

    let appOpened = false;
    const onVisibilityChange = () => {
      if (document.hidden) appOpened = true;
    };
    document.addEventListener("visibilitychange", onVisibilityChange, { once: true });
    openInNewPage("bosszp://bosszhipin.app");
    setTimeout(() => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      if (!appOpened && !document.hidden) openInNewPage("https://m.zhipin.com/");
    }, 1500);
  }, []);

  const analyzeMatch = useCallback(async () => {
    if (!selected || !analysis) return;
    if (!profile.major.trim() || !profile.targetDirection.trim()) { openProfileEditor(); return; }
    const cacheId = `${selected.id}:${profileFingerprint(profile)}`;
    const cached = matchCache.current.get(cacheId);
    if (cached) { setMatchAnalysis(cached); return; }
    const requestId = ++matchSequenceRef.current;
    setIsMatching(true); setMatchAnalysis(null);
    try {
      const response = await fetch("/api/analyze-match", {
        method: "POST",
        headers: buildLlmHeaders(activeMode, customLlm, apiAccessToken, deviceId),
        body: JSON.stringify({ company: selected, companyAnalysis: analysis, profile }),
      });
      const data: unknown = await response.json();
      if ((response.status === 401 || response.status === 429) && activeMode === "license") {
        localStorage.removeItem(API_ACCESS_TOKEN_STORAGE_KEY);
        setApiReady(false);
        setApiAccessToken("");
        setAppReady(false);
        setOnboardingTab("license");
        setActivationMessage(
          typeof data === "object" && data && "error" in data
            ? String(data.error)
            : "平台 AI 使用权限已失效或次数已用完，请重新激活。",
        );
      }
      if (!response.ok) throw new Error(typeof data === "object" && data && "error" in data ? String(data.error) : "匹配分析失败");
      if (!isMatchAnalysis(data)) throw new Error("匹配分析结果格式异常");
      matchCache.current.set(cacheId, data);
      if (requestId === matchSequenceRef.current) setMatchAnalysis(data);
      try {
        const raw = localStorage.getItem(MATCH_CACHE_KEY);
        const saved = raw ? JSON.parse(raw) : {};
        saved[cacheId] = { analysis: data, cachedAt: Date.now() };
        localStorage.setItem(MATCH_CACHE_KEY, JSON.stringify(saved));
      } catch { /* 本地缓存不可用时仍保留当前会话缓存 */ }
    } catch (reason) {
      const fallbackNote =
        activeMode === "custom"
          ? "请点击左下角「AI 设置」检查 API Key 或模型额度后重试。"
          : activeMode === "server"
            ? "请稍后重试，或在左下角「AI 设置」切换为自定义模型。"
            : "请稍后重新尝试。";
      if (requestId === matchSequenceRef.current) {
        setMatchAnalysis({
          score: 0,
          level: "匹配较低",
          summary: reason instanceof Error ? reason.message : "暂时无法完成匹配分析。",
          strengths: [],
          gaps: [],
          recommendedRoles: [],
          actions: [],
          note: fallbackNote,
        });
      }
    } finally {
      if (requestId === matchSequenceRef.current) setIsMatching(false);
    }
  }, [activeMode, analysis, apiAccessToken, customLlm, deviceId, openProfileEditor, profile, selected]);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(ANALYSIS_CACHE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw) as Record<string, { analysis?: CompanyAnalysis; cachedAt?: number }>;
      const now = Date.now();
      const freshEntries = Object.entries(saved).filter(([, item]) => isCompanyAnalysis(item?.analysis) && item.cachedAt && now - item.cachedAt < ANALYSIS_CACHE_TTL);
      freshEntries.forEach(([id, item]) => analysisCache.current.set(id, item.analysis!));
      if (freshEntries.length !== Object.keys(saved).length) {
        localStorage.setItem(ANALYSIS_CACHE_KEY, JSON.stringify(Object.fromEntries(freshEntries)));
      }
    } catch { /* 忽略损坏或不可访问的本地缓存 */ }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      try {
        const savedProfile = JSON.parse(localStorage.getItem(PROFILE_STORAGE_KEY) || "null") as UserProfile | null;
        if (savedProfile && typeof savedProfile.major === "string" && typeof savedProfile.targetDirection === "string" && typeof savedProfile.resume === "string") {
          setProfile(savedProfile); setProfileDraft(savedProfile);
        }
        const savedFavorites = JSON.parse(localStorage.getItem(FAVORITES_STORAGE_KEY) || "[]") as Company[];
        if (Array.isArray(savedFavorites)) setFavorites(savedFavorites.filter((item) => item && typeof item.id === "string" && typeof item.name === "string" && Array.isArray(item.location)));
        const rawMatches = localStorage.getItem(MATCH_CACHE_KEY);
        if (rawMatches) {
          const savedMatches = JSON.parse(rawMatches) as Record<string, { analysis?: MatchAnalysis; cachedAt?: number }>;
          const now = Date.now();
          const freshEntries = Object.entries(savedMatches).filter(([, item]) => isMatchAnalysis(item?.analysis) && item.cachedAt && now - item.cachedAt < ANALYSIS_CACHE_TTL);
          freshEntries.forEach(([id, item]) => matchCache.current.set(id, item.analysis!));
          if (freshEntries.length !== Object.keys(savedMatches).length) localStorage.setItem(MATCH_CACHE_KEY, JSON.stringify(Object.fromEntries(freshEntries)));
        }
      } catch { /* 忽略损坏或不可访问的本地数据 */ }
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!appReady || !appConfig) return;
    let disposed = false;
    async function initializeMap() {
      try {
        if (!appConfig?.configured) throw new Error("请先配置高德地图 Key 与安全密钥");
        const AMap = await loadAmap(appConfig);
        if (disposed || !mapContainer.current) return;
        amapRef.current = AMap;
        mapRef.current = new AMap.Map(mapContainer.current, { zoom: 11, center: FALLBACK_CENTER, viewMode: "2D", mapStyle: "amap://styles/normal", showLabel: true });
        setIsMapReady(true);
        mapRef.current.addControl(new AMap.Scale({ position: "RB" }));
        mapRef.current.on("moveend", scheduleMapSearch);
        mapRef.current.on("zoomend", scheduleMapSearch);
        locate();
      } catch (reason) {
        setIsLocating(false); setStatus("地图尚未配置"); setError(reason instanceof Error ? reason.message : "地图初始化失败");
      }
    }
    void initializeMap();
    return () => {
      disposed = true;
      if (mapSearchTimerRef.current) clearTimeout(mapSearchTimerRef.current);
      if (bossNoticeTimerRef.current) clearTimeout(bossNoticeTimerRef.current);
      mapRef.current?.destroy(); mapRef.current = null;
      setIsMapReady(false);
    };
  }, [appConfig, appReady, locate, scheduleMapSearch]);

  useEffect(() => { if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => undefined); }, []);

  useEffect(() => {
    const context = (document as Document & { modelContext?: { registerTool: (tool: unknown, options?: { signal?: AbortSignal }) => void | Promise<void> } }).modelContext;
    if (!context?.registerTool) return;
    const lifecycle = new AbortController();
    const register = async () => {
      await context.registerTool({
        name: "list_nearby_companies",
        title: "查看附近公司",
        description: "返回地图当前检索到的附近公司、距离与地址。",
        inputSchema: { type: "object", properties: {}, additionalProperties: false },
        annotations: { readOnlyHint: true, untrustedContentHint: true },
        execute: () => ({ count: companies.length, companies: companies.slice(0, 30).map(({ id, name, address, type, distance }) => ({ id, name, address, type, distance })) }),
      }, { signal: lifecycle.signal });
      await context.registerTool({
        name: "open_company_profile",
        title: "打开公司分析",
        description: "打开当前地图中某家公司的 AI 求职分析。",
        inputSchema: { type: "object", properties: { companyId: { type: "string", description: "list_nearby_companies 返回的公司 ID" } }, required: ["companyId"], additionalProperties: false },
        annotations: { readOnlyHint: false, untrustedContentHint: true },
        execute: async (input: unknown) => {
          const companyId = typeof input === "object" && input && "companyId" in input ? String((input as { companyId: unknown }).companyId) : "";
          const company = companies.find((item) => item.id === companyId);
          if (!company) throw new Error("未找到该公司，请先读取附近公司列表。");
          selectCompany(company);
          await openCompanyDetailsRef.current(company);
          return { selected: true, company: company.name };
        },
      }, { signal: lifecycle.signal });
    };
    void register().catch(() => undefined);
    return () => lifecycle.abort();
  }, [companies, selectCompany]);

  if (activationChecking) {
    return (
      <main className="activation-shell">
        <section className="activation-card activation-loading">
          <RefreshCw size={24} />
          <h1>正在初始化服务</h1>
          <p>正在加载配置并检查 AI 服务状态，请稍候…</p>
        </section>
      </main>
    );
  }

  if (!appReady) {
    return (
      <main className="activation-shell">
        <section className="activation-card">
          <div className="activation-brand">
            <span><Building2 size={22} /></span>
            <div>
              <strong>找公司</strong>
              <small>AI 接入配置 · OpenAI 兼容云端模型 / CMAP 授权</small>
            </div>
          </div>

          <div className="activation-intro">
            <h1>配置 AI 服务开始使用</h1>
            <p>可直接使用自己的 OpenAI 兼容云端模型接口，也可输入统一许可证平台提供的 CMAP 激活码。</p>
          </div>

          <div className="mode-tabs" role="tablist" aria-label="AI 接入方式">
            <button
              type="button"
              role="tab"
              aria-selected={onboardingTab === "custom"}
              className={onboardingTab === "custom" ? "active" : ""}
              onClick={() => { setOnboardingTab("custom"); setTestResult(null); }}
            >
              <Cpu size={15} />
              <span>自定义 AI 模型（OpenAI 兼容）</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={onboardingTab === "license"}
              className={onboardingTab === "license" ? "active" : ""}
              onClick={() => { setOnboardingTab("license"); setTestResult(null); }}
            >
              <KeyRound size={15} />
              <span>输入 CMAP 激活码</span>
            </button>
          </div>

          {onboardingTab === "custom" ? (
            <div className="custom-onboarding-panel">
              <CustomLlmFormPanel
                idPrefix="onboarding"
                draft={customDraft}
                selectedConfigId={selectedConfigId}
                savedProfiles={savedCustomProfiles}
                activeCustomId={activeMode === "custom" && isCustomLlmReady(customLlm) ? customLlm.id : ""}
                showApiKey={showApiKey}
                testBusy={testBusy}
                submitLabel="保存并使用该模型"
                onSelectPreset={selectPresetConfig}
                onSelectSavedProfile={selectSavedCustomProfile}
                onStartNewCustom={startNewCustomModel}
                onRemoveProfile={removeCustomProfile}
                onChangeDraft={(next) => { setCustomDraft(next); setTestResult(null); }}
                onToggleShowApiKey={() => setShowApiKey((prev) => !prev)}
                onTest={() => void testLlmConnection("custom")}
                onReset={resetCustomDraft}
                onSubmit={saveCustomConfig}
              />

              <p className="config-privacy-tip">配置仅保存在当前浏览器 localStorage，请求通过当前站点服务端转发，不会落盘存储你的密钥。</p>
            </div>
          ) : (
            <div className={`activation-step ${licenseReady && apiReady ? "complete" : "active"}`}>
              <div className="activation-step-number">{licenseReady && apiReady ? <Check size={17} /> : "1"}</div>
              <div className="activation-step-body">
                <div><ShieldCheck size={17} /><strong>找公司激活码</strong></div>
                {!appConfig?.hasLicenseServer ? (
                  <p>当前部署未配置统一许可证服务器（<code>LICENSE_SERVER_URL</code>），请切换到「自定义 AI 模型」使用自己的模型接口。</p>
                ) : (
                  <>
                    <p>{licenseReady && apiReady ? apiUsageMessage : "输入管理员提供的 CMAP 激活码，将绑定当前设备。"}</p>
                    <form onSubmit={activateProduct}>
                      <input
                        value={productCode}
                        onChange={(event) => setProductCode(event.target.value.toUpperCase())}
                        placeholder="CMAP-XXXX-XXXX-XXXX-XXXX"
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <button disabled={activationBusy || !productCode.trim()}>
                        {activationBusy ? "激活中…" : "立即激活"}
                      </button>
                    </form>
                  </>
                )}
              </div>
            </div>
          )}

          {testResult && (
            <div className={`activation-message ${testResult.ok ? "success" : "error"}`} role="status">
              {testResult.message}
            </div>
          )}
          {activationMessage && !testResult && (
            <div className="activation-message" role="status">{activationMessage}</div>
          )}

          <div className="activation-foot">设备标识 · {deviceId ? deviceId.slice(-12) : "正在生成"}</div>
        </section>
      </main>
    );
  }

  const activeCustomDisplayName = customLlm.displayName.trim() || customLlm.model.trim() || "未命名模型";
  const activeModeLabel =
    activeMode === "server"
      ? "服务端直连"
      : activeMode === "custom"
        ? `自定义 · ${activeCustomDisplayName}`
        : apiUsageMessage || "平台激活码";

  return (
    <main className="app-shell">
      <section className="map-stage" aria-label="附近公司地图">
        <div ref={mapContainer} className="map-canvas" />
        <div className="map-overlays">
          <header className="topbar">
            <div className="brand-mark"><Building2 size={20} strokeWidth={2.2} /></div>
            <div className="brand-copy"><strong>找公司</strong></div>
            <div className="status-pill"><span className={error ? "status-dot error" : "status-dot"} />{status}</div>
          </header>
          <form className="place-search" onSubmit={searchPlace}>
            <Search size={17} />
            <input value={placeQuery} onChange={(event) => setPlaceQuery(event.target.value)} placeholder="搜索地点、街道或建筑" aria-label="搜索地点" />
            {placeQuery && <button className="clear-place" type="button" onClick={() => setPlaceQuery("")} aria-label="清空地点"><X size={15} /></button>}
            <button className="submit-place" type="submit" disabled={!isMapReady || isPlaceSearching || !placeQuery.trim()}>{isPlaceSearching ? "搜索中" : "定位"}</button>
          </form>
          <div className="location-card">
            <span className="location-icon"><LocateFixed size={16} /></span>
            <span className="location-copy"><small>我的位置</small><strong>{userAddress}</strong>{userCoordinates && <em>{userCoordinates[1].toFixed(6)}, {userCoordinates[0].toFixed(6)}</em>}</span>
          </div>
          <div className="range-control" aria-label="搜索范围">
            <span>当前 {formatRadius(searchRadius)}</span>
            {RANGE_OPTIONS.map((radius) => <button className={searchRadius === radius ? "active" : ""} key={radius} onClick={() => changeSearchRadius(radius)} disabled={!isMapReady}>{formatRadius(radius)}</button>)}
            <small>拖动地图后自动刷新</small>
          </div>
        </div>

        <div className="map-controls">
          <Button className="home-button" variant="secondary" onClick={returnToUserLocation} disabled={!isMapReady || !userCoordinates || isLocating} aria-label="回到我的位置"><Navigation size={17} />回到我的位置</Button>
          <Button className="mobile-results-button" onClick={() => setMobileListOpen(true)}><Search size={17} /> {companies.length} 家公司</Button>
        </div>

        <div className="utility-controls">
          <Button size="icon" variant="secondary" onClick={openProfileEditor} aria-label="个人信息" title="个人信息"><UserRound size={18} /></Button>
          <Button size="icon" variant="secondary" onClick={() => { setProfileOpen(false); setAiSettingsOpen(false); setFavoritesOpen(true); }} aria-label={`收藏公司，${favorites.length} 家`} title="收藏公司"><Heart size={18} />{favorites.length > 0 && <span className="favorites-badge">{favorites.length > 99 ? "99+" : favorites.length}</span>}</Button>
          <Button
            className="ai-settings-button"
            variant="secondary"
            onClick={openAiSettings}
            aria-label={`AI 设置（${activeModeLabel}）`}
            title={`AI 设置 · ${activeModeLabel}`}
          >
            <SlidersHorizontal size={18} />
            <em className="ai-settings-label">
              {activeMode === "custom" ? activeCustomDisplayName : "AI 设置"}
            </em>
          </Button>
        </div>

        {error && <div className="error-toast" role="alert">{error}</div>}
        {bossNotice && <div className="boss-toast" role="status">{bossNotice}</div>}

        {selected && !detailOpen && (
          <section className="company-preview" aria-live="polite">
            <button className="preview-close" onClick={closeCompanyPreview} aria-label="关闭公司预览"><X size={16} /></button>
            <div className="preview-copy"><strong>{selected.name}</strong><span><MapPin size={13} />{formatDistance(selected.distance)} · {selected.type || "公司企业"}</span><small>{selected.address}</small></div>
            <div className="preview-actions">
              <Button className={`favorite-button ${favorites.some((item) => item.id === selected.id) ? "active" : ""}`} size="icon" variant="secondary" onClick={() => toggleFavorite(selected)} aria-label={favorites.some((item) => item.id === selected.id) ? "取消收藏" : "收藏公司"}><Heart size={17} fill={favorites.some((item) => item.id === selected.id) ? "currentColor" : "none"} /></Button>
              <Button className="preview-action" onClick={() => void openCompanyDetails(selected)}>查看公司详情<ChevronRight size={16} /></Button>
            </div>
          </section>
        )}
      </section>

      <aside className={`company-panel ${mobileListOpen ? "mobile-open" : ""}`} aria-label="附近公司列表">
        <div className="panel-head"><h1>附近公司</h1><Button className="mobile-close" size="icon" variant="ghost" onClick={() => setMobileListOpen(false)} aria-label="关闭列表"><X size={20} /></Button></div>
        <div className="panel-summary"><Navigation size={15} />{center ? `${searchOrigin} · ${formatRadius(searchRadius)}` : "等待定位"}</div>
        <div className="company-list">
          {(isLocating || isSearching) && companies.length === 0 ? Array.from({ length: 6 }).map((_, index) => <div className="company-skeleton" key={index}><Skeleton className="h-10 w-10 rounded-xl" /><div><Skeleton className="mb-2 h-4 w-36" /><Skeleton className="h-3 w-48" /></div></div>) : companies.length ? companies.map((company, index) =>
            <button className={`company-row ${selected?.id === company.id ? "active" : ""}`} key={company.id} onClick={() => selectCompany(company)}>
              <span className="rank">{index + 1}</span><span className="company-row-copy"><strong>{company.name}</strong><small>{company.address}</small><span><MapPin size={12} /> {formatDistance(company.distance)} · {company.type || "公司企业"}</span></span>
            </button>
          ) : <div className="empty-state"><Search size={28} /><strong>还没有搜索结果</strong><span>开启定位后，将自动寻找附近公司。</span><Button onClick={locate} disabled={!isMapReady}><RefreshCw size={16} />重新定位</Button></div>}
        </div>
      </aside>

      {selected && detailOpen && (
        <section className="detail-card" aria-live="polite">
          <div className="detail-head">
            <Button className="detail-back" size="icon" variant="ghost" onClick={() => setDetailOpen(false)} aria-label="返回公司预览"><ChevronLeft size={22} /></Button>
            <div className="detail-title"><h2>{selected.name}</h2><p><MapPin size={13} /> {selected.address}</p></div>
            <Button className={`detail-favorite ${favorites.some((item) => item.id === selected.id) ? "active" : ""}`} size="icon" variant="ghost" onClick={() => toggleFavorite(selected)} aria-label={favorites.some((item) => item.id === selected.id) ? "取消收藏" : "收藏公司"}><Heart size={19} fill={favorites.some((item) => item.id === selected.id) ? "currentColor" : "none"} /></Button>
            <Button className="detail-close" size="icon" variant="ghost" onClick={() => setDetailOpen(false)} aria-label="关闭公司详情"><X size={20} /></Button>
          </div>
          {isAnalyzing ? (
            <div className="analysis-loading"><div className="detail-loading-spinner" aria-hidden="true"><RefreshCw size={22} /></div><strong>正在加载公司详情</strong><span>请稍候…</span><Skeleton className="mt-4 h-20 w-full rounded-2xl" /></div>
          ) : analysis ? (
            <div className="analysis-body">
              <div className="analysis-meta"><div className="industry-chip"><Sparkles size={14} /> {analysis.industry}</div></div>
              <p className="analysis-summary">{analysis.summary}</p>
              {analysis.industry === "分析未完成" && (
                <div className="analysis-error-actions">
                  <Button variant="outline" size="sm" onClick={openAiSettings}><SlidersHorizontal size={14} />打开 AI 设置</Button>
                  <Button variant="secondary" size="sm" onClick={() => void openCompanyDetails(selected)}><RefreshCw size={14} />重试分析</Button>
                </div>
              )}
              <section className="boss-link-card"><div><strong>招聘信息以平台实时数据为准</strong><span>公司名会自动复制，打开后直接粘贴搜索。</span></div><Button onClick={() => openBossZhipin(selected.name)}>打开 BOSS 直聘查看<ExternalLink size={16} /></Button></section>
              {!!analysis.suitableMajors.length && <div className="analysis-section"><h3><BriefcaseBusiness size={16} /> 适合的专业</h3><div className="tag-list">{analysis.suitableMajors.map((item) => <span key={item}>{item}</span>)}</div></div>}
              {!!analysis.suitableRoles.length && <div className="analysis-section"><h3>可能的岗位方向</h3><div className="role-list">{analysis.suitableRoles.map((item) => <span key={item}>{item}</span>)}</div></div>}
              {!!analysis.highlights.length && <div className="analysis-section"><h3>投递前关注</h3><ul>{analysis.highlights.map((item) => <li key={item}>{item}</li>)}</ul></div>}
              <section className="match-card">
                <div><Target size={18} /><span><strong>个人匹配度</strong><small>{profile.major && profile.targetDirection ? `${profile.major} · ${profile.targetDirection}` : "完善专业和求职方向后可分析"}</small></span></div>
                {isMatching ? (
                  <div className="match-loading"><RefreshCw size={17} />正在分析匹配度…</div>
                ) : matchAnalysis ? (
                  <div className="match-result">
                    <div className="match-score"><strong>{matchAnalysis.score}</strong><span>分 · {matchAnalysis.level}</span></div>
                    <p>{matchAnalysis.summary}</p>
                    {matchAnalysis.score === 0 && !matchAnalysis.strengths.length && !matchAnalysis.actions.length && (
                      <div className="analysis-error-actions">
                        <Button variant="outline" size="sm" onClick={openAiSettings}><SlidersHorizontal size={14} />打开 AI 设置</Button>
                      </div>
                    )}
                    {!!matchAnalysis.strengths.length && <div><h4>匹配优势</h4><ul>{matchAnalysis.strengths.map((item) => <li key={item}>{item}</li>)}</ul></div>}
                    {!!matchAnalysis.gaps.length && <div><h4>需要补足</h4><ul>{matchAnalysis.gaps.map((item) => <li key={item}>{item}</li>)}</ul></div>}
                    {!!matchAnalysis.recommendedRoles.length && <div><h4>推荐岗位</h4><div className="tag-list">{matchAnalysis.recommendedRoles.map((item) => <span key={item}>{item}</span>)}</div></div>}
                    {!!matchAnalysis.actions.length && <div><h4>下一步行动</h4><ol>{matchAnalysis.actions.map((item) => <li key={item}>{item}</li>)}</ol></div>}
                    <small>{matchAnalysis.note}</small>
                  </div>
                ) : (
                  <Button onClick={() => void analyzeMatch()}>{profile.major && profile.targetDirection ? "查看个人匹配度" : "先完善个人信息"}<ChevronRight size={16} /></Button>
                )}
              </section>
              <p className="analysis-note">{analysis.note}</p>
            </div>
          ) : null}
        </section>
      )}

      {profileOpen && (
        <section className="management-card profile-card" aria-label="个人信息">
          <div className="management-head"><div><UserRound size={20} /><h2>个人信息</h2></div><Button size="icon" variant="ghost" onClick={() => setProfileOpen(false)} aria-label="关闭个人信息"><X size={20} /></Button></div>
          <form className="profile-form" onSubmit={saveProfile}>
            <p>资料只保存在当前设备；仅在你主动分析匹配度时发送给当前配置的 AI 服务。</p>
            <label>所学专业<input value={profileDraft.major} onChange={(event) => setProfileDraft((current) => ({ ...current, major: event.target.value }))} placeholder="例如：计算机科学与技术" maxLength={160} required /></label>
            <label>想投递的方向<input value={profileDraft.targetDirection} onChange={(event) => setProfileDraft((current) => ({ ...current, targetDirection: event.target.value }))} placeholder="例如：前端开发、产品经理" maxLength={300} required /></label>
            <label>个人简历<textarea value={profileDraft.resume} onChange={(event) => setProfileDraft((current) => ({ ...current, resume: event.target.value }))} placeholder="可粘贴教育背景、项目经历、实习经历和技能；选填" maxLength={12000} rows={12} /></label>
            <div className="profile-form-footer"><small>{profileDraft.resume.length} / 12000</small><Button type="submit"><Save size={16} />保存信息</Button></div>
          </form>
        </section>
      )}

      {favoritesOpen && (
        <section className="management-card favorites-card" aria-label="收藏公司">
          <div className="management-head"><div><Heart size={20} /><h2>收藏公司</h2></div><Button size="icon" variant="ghost" onClick={() => setFavoritesOpen(false)} aria-label="关闭收藏"><X size={20} /></Button></div>
          <div className="favorites-list">{favorites.length ? favorites.map((company) => <div className="favorite-row" key={company.id}><button onClick={() => { setFavoritesOpen(false); selectCompany(company); }}><strong>{company.name}</strong><span>{company.address}</span><small><MapPin size={12} />{formatDistance(company.distance)} · {company.type || "公司企业"}</small></button><button className="remove-favorite" onClick={() => toggleFavorite(company)} aria-label={`取消收藏 ${company.name}`}><Trash2 size={16} /></button></div>) : <div className="favorites-empty"><Heart size={28} /><strong>还没有收藏公司</strong><span>在公司预览或详情中点击心形按钮即可收藏。</span></div>}</div>
        </section>
      )}

      {aiSettingsOpen && (
        <section className="management-card ai-settings-card" aria-label="AI 设置">
          <div className="management-head">
            <div><SlidersHorizontal size={20} /><h2>AI 设置</h2></div>
            <Button size="icon" variant="ghost" onClick={() => setAiSettingsOpen(false)} aria-label="关闭 AI 设置"><X size={20} /></Button>
          </div>

          <div className="ai-settings-body">
            <div className="ai-mode-banner">
              <small>当前启用</small>
              <strong>{activeModeLabel}</strong>
            </div>

            <div className="settings-mode-switcher" role="tablist" aria-label="切换 AI 模式">
              {appConfig?.hasServerLlm && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={settingsTab === "server"}
                  className={settingsTab === "server" ? "active" : ""}
                  onClick={() => { setSettingsTab("server"); setTestResult(null); }}
                >
                  <Server size={14} />
                  <span>服务端默认</span>
                </button>
              )}
              <button
                type="button"
                role="tab"
                aria-selected={settingsTab === "custom"}
                className={settingsTab === "custom" ? "active" : ""}
                onClick={() => { setSettingsTab("custom"); setTestResult(null); }}
              >
                <Cpu size={14} />
                <span>自定义模型</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={settingsTab === "license"}
                className={settingsTab === "license" ? "active" : ""}
                onClick={() => { setSettingsTab("license"); setTestResult(null); }}
              >
                <KeyRound size={14} />
                <span>CMAP 激活码</span>
              </button>
            </div>

            {settingsTab === "server" && appConfig?.hasServerLlm && (
              <div className="settings-section">
                <p className="settings-hint">当前服务器已配置环境变量直连模型，无需在浏览器填写 API Key 即可使用。</p>
                <div className="llm-form-actions">
                  <button
                    type="button"
                    className="secondary-action"
                    disabled={testBusy}
                    onClick={() => void testLlmConnection("server")}
                  >
                    {testBusy ? "测试中…" : "测试服务端连接"}
                  </button>
                  <button
                    type="button"
                    className="primary-action"
                    disabled={activeMode === "server"}
                    onClick={applyServerMode}
                  >
                    {activeMode === "server" ? "当前已启用" : "切换到服务端模式"}
                  </button>
                </div>
              </div>
            )}

            {settingsTab === "custom" && (
              <div className="settings-section">
                <CustomLlmFormPanel
                  idPrefix="settings"
                  draft={customDraft}
                  selectedConfigId={selectedConfigId}
                  savedProfiles={savedCustomProfiles}
                  activeCustomId={activeMode === "custom" && isCustomLlmReady(customLlm) ? customLlm.id : ""}
                  showApiKey={showApiKey}
                  testBusy={testBusy}
                  submitLabel="保存并使用该模型"
                  onSelectPreset={selectPresetConfig}
                  onSelectSavedProfile={selectSavedCustomProfile}
                  onStartNewCustom={startNewCustomModel}
                  onRemoveProfile={removeCustomProfile}
                  onChangeDraft={(next) => { setCustomDraft(next); setTestResult(null); }}
                  onToggleShowApiKey={() => setShowApiKey((prev) => !prev)}
                  onTest={() => void testLlmConnection("custom")}
                  onReset={resetCustomDraft}
                  onSubmit={saveCustomConfig}
                />

                {isCustomLlmReady(customLlm) && (
                  <button type="button" className="danger-text-button" onClick={clearCustomConfig}>
                    <Trash2 size={14} />
                    <span>清除当前自定义配置</span>
                  </button>
                )}
              </div>
            )}

            {settingsTab === "license" && (
              <div className="settings-section">
                {!appConfig?.hasLicenseServer ? (
                  <p className="settings-hint">当前部署未启用统一许可证服务器（<code>LICENSE_SERVER_URL</code>），无法使用 CMAP 激活码。</p>
                ) : (
                  <>
                    <div className="license-status-card">
                      <div>
                        <span>授权状态</span>
                        <strong>{licenseReady && apiReady ? "已激活" : "未激活或已过期"}</strong>
                      </div>
                      <div>
                        <span>剩余额度</span>
                        <strong>{licenseReady && apiReady ? apiUsageMessage : "暂无可用次数"}</strong>
                      </div>
                      <div>
                        <span>设备标识</span>
                        <strong>{deviceId ? deviceId.slice(-12) : "-"}</strong>
                      </div>
                    </div>

                    {licenseReady && apiReady && (
                      <div className="llm-form-actions">
                        <button
                          type="button"
                          className="secondary-action"
                          disabled={activationBusy}
                          onClick={() => void refreshLicenseStatus()}
                        >
                          {activationBusy ? "刷新中…" : "刷新剩余次数"}
                        </button>
                        <button
                          type="button"
                          className="primary-action"
                          disabled={activeMode === "license"}
                          onClick={applyLicenseMode}
                        >
                          {activeMode === "license" ? "当前已启用" : "使用激活码模式"}
                        </button>
                      </div>
                    )}

                    <form className="license-renew-form" onSubmit={activateProduct}>
                      <label>
                        {licenseReady && apiReady ? "更换或续期激活码" : "输入 CMAP 激活码"}
                        <div className="license-inline-row">
                          <input
                            value={productCode}
                            onChange={(event) => setProductCode(event.target.value.toUpperCase())}
                            placeholder="CMAP-XXXX-XXXX-XXXX-XXXX"
                            autoComplete="off"
                            spellCheck={false}
                          />
                          <button disabled={activationBusy || !productCode.trim()}>
                            {activationBusy ? "激活中…" : "激活"}
                          </button>
                        </div>
                      </label>
                    </form>

                    {(licenseReady || apiAccessToken) && (
                      <button type="button" className="danger-text-button" onClick={clearLicenseCredentials}>
                        <Trash2 size={14} />
                        <span>清除本机激活信息</span>
                      </button>
                    )}
                  </>
                )}
              </div>
            )}

            {testResult && (
              <div className={`activation-message ${testResult.ok ? "success" : "error"}`} role="status">
                {testResult.message}
              </div>
            )}
            {activationMessage && !testResult && (
              <div className="activation-message" role="status">{activationMessage}</div>
            )}
          </div>
        </section>
      )}
    </main>
  );
}
