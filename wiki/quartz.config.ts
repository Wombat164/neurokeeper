// quartz.config.ts - Quartz v4 configuration for the neurokeeper documentation site.
//
// Verified against the official Quartz v4 docs + the canonical v4 branch (June 2026):
//   - Configuration reference:  https://quartz.jzhao.xyz/configuration
//   - Plugin catalog:           https://quartz.jzhao.xyz/plugins
//   - Canonical v4 config.ts:   https://github.com/jackyzha0/quartz/blob/v4/quartz.config.ts
//   - GitHub Pages hosting:     https://github.com/jackyzha0/quartz/blob/v4/docs/hosting.md
//
// NOTE (version): the live docs site (quartz.jzhao.xyz) has moved on to Quartz v5, whose config is
// YAML (quartz.config.yaml) with `source/enabled/order` plugin entries. This file targets v4, whose
// config is this TypeScript module (`Plugin.X()` from `./quartz/plugins`). The schema below mirrors
// the v4-branch default config verbatim, changing only pageTitle, baseUrl, analytics, and the footer.
//
// The Quartz framework itself is NOT vendored in this repo (see wiki/README.md). At build time the v4
// framework is fetched and this file + quartz.layout.ts + content/ are overlaid into it. The relative
// imports below ("./quartz/cfg", "./quartz/plugins") resolve once this file sits at the Quartz root.

import { QuartzConfig } from "./quartz/cfg"
import * as Plugin from "./quartz/plugins"

/**
 * Quartz 4 Configuration - neurokeeper
 */
const config: QuartzConfig = {
  configuration: {
    pageTitle: "neurokeeper",
    enableSPA: true,
    enablePopovers: true,
    // No third-party analytics by default (privacy-friendly for an OSS docs site).
    // To enable: analytics: { provider: "plausible" } | { provider: "google", tagId: "..." } | etc.
    analytics: null,
    locale: "en-US",
    // PLACEHOLDER - replace with your GitHub Pages URL (host/path, no protocol, no trailing slash).
    // Required for sitemap + RSS absolute URLs and for correct cross-page links once deployed.
    baseUrl: "wombat164.github.io/neurokeeper",
    ignorePatterns: ["private", "templates", ".obsidian"],
    defaultDateType: "modified",   // Quartz v4 requires this (created | modified | published)
    theme: {
      fontOrigin: "googleFonts",
      cdnCaching: true,
      typography: {
        // Inter is the wordmark's own family (assets/brand/BRAND.md); one family for headings and body.
        header: "Inter",
        body: "Inter",
        code: "IBM Plex Mono",
      },
      colors: {
        // Brand palette (assets/brand/BRAND.md): ink #334155, accent #10B981, accent-dark #34D399,
        // ink-dark #E2E8F0, social-outer #022C22. Links use a darker emerald in light mode because #10B981
        // is only about 2.4:1 on white; hover uses the deep brand emerald #065F46 (about 8:1).
        lightMode: {
          light: "#f8fafc",
          lightgray: "#e2e8f0",
          gray: "#64748b",
          darkgray: "#334155",
          dark: "#1e293b",
          secondary: "#047857",
          tertiary: "#065f46",
          highlight: "rgba(16, 185, 129, 0.10)",
          textHighlight: "#34d39955",
        },
        darkMode: {
          light: "#022c22",
          lightgray: "#0f4a3a",
          gray: "#8fb3a6",
          darkgray: "#e2e8f0",
          dark: "#f1f5f9",
          secondary: "#34d399",
          tertiary: "#6ee7b7",
          highlight: "rgba(52, 211, 153, 0.12)",
          textHighlight: "#34d39944",
        },
      },
    },
  },
  plugins: {
    transformers: [
      Plugin.FrontMatter(),
      Plugin.CreatedModifiedDate({
        priority: ["frontmatter", "git", "filesystem"],
      }),
      // Syntax highlighting (build-time, via rehype/Shiki).
      Plugin.SyntaxHighlighting({
        theme: {
          light: "github-light",
          dark: "github-dark",
        },
        keepBackground: false,
      }),
      // Obsidian-flavored markdown: preserves [[wikilinks]], ![[embeds]], > [!callout]s, tags.
      Plugin.ObsidianFlavoredMarkdown({ enableInHtmlEmbed: false }),
      Plugin.GitHubFlavoredMarkdown(),
      Plugin.TableOfContents(),
      // Resolve [[wikilinks]] by shortest unique path (matches Obsidian default).
      Plugin.CrawlLinks({ markdownLinkResolution: "shortest" }),
      Plugin.Description(),
      Plugin.Latex({ renderEngine: "katex" }),
    ],
    filters: [Plugin.RemoveDrafts()],
    emitters: [
      Plugin.AliasRedirects(),
      Plugin.ComponentResources(),
      Plugin.ContentPage(),
      Plugin.FolderPage(),
      Plugin.TagPage(),
      Plugin.ContentIndex({
        enableSiteMap: true,
        enableRSS: true,
      }),
      Plugin.Assets(),
      Plugin.Static(),
      Plugin.Favicon(),
      Plugin.NotFoundPage(),
      Plugin.CustomOgImages(),
    ],
  },
}

export default config
