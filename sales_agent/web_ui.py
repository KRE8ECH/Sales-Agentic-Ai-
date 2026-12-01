import http.server
import socketserver
import json
import html
import os
import urllib.parse
from datetime import datetime
from typing import Dict, Any

from sales_agent.config import config
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.commands import parse_user_command

db = Database()
_boot_settings = db.get_product_settings()
ollama = OllamaClient(
    nvidia_api_key=_boot_settings.get("nvidia_api_key") or None,
    gemini_api_key=_boot_settings.get("gemini_api_key") or None
)
orchestrator = OutreachOrchestrator(db=db, ollama=ollama)

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>SalesAgentic AI | Autonomous Sales Engineering &amp; Outbound Engine</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    /* ==========================================================================
       Clay Design System (clay.com) — OpenDesignMD Specification
       ========================================================================== */
    :root {
      /* Colors */
      --color-primary: #0a0a0a;
      --color-primary-active: #1f1f1f;
      --color-primary-disabled: #e5e5e5;
      --color-ink: #0a0a0a;
      --color-body: #3a3a3a;
      --color-body-strong: #1a1a1a;
      --color-muted: #6a6a6a;
      --color-muted-soft: #9a9a9a;
      --color-hairline: #e5e5e5;
      --color-hairline-soft: #f0f0f0;

      /* Surfaces */
      --color-canvas: #fffaf0;
      --color-surface-soft: #faf5e8;
      --color-surface-card: #f5f0e0;
      --color-surface-strong: #ebe6d6;
      --color-surface-dark: #0a1a1a;
      --color-surface-dark-elevated: #1a2a2a;
      --color-surface-white: #ffffff;

      /* On-Color Text */
      --color-on-primary: #ffffff;
      --color-on-dark: #ffffff;
      --color-on-dark-soft: #a0a0a0;

      /* Saturated Feature Card Palette */
      --brand-pink: #ff4d8b;
      --brand-teal: #1a3a3a;
      --brand-lavender: #b8a4ed;
      --brand-peach: #ffb084;
      --brand-ochre: #e8b94a;
      --brand-mint: #a4d4c5;
      --brand-coral: #ff6b5a;
      --brand-yellow: #d4ed31;

      /* Semantics */
      --color-success: #22c55e;
      --color-warning: #f59e0b;
      --color-error: #ef4444;
      --semantic-positive: #16a34a;
      --semantic-warning: #d97706;
      --semantic-negative: #dc2626;

      /* Semantic Mappings */
      --surface-page: var(--color-canvas);
      --surface-card: #ffffff;
      --surface-soft: var(--color-surface-soft);
      --surface-raised: var(--color-surface-card);
      --surface-deep: #ffffff;
      --border-hairline: var(--color-hairline);
      --border-subtle: var(--color-surface-strong);
      --border-focus: var(--color-primary);
      --text-primary: var(--color-ink);
      --text-secondary: var(--color-body);
      --text-muted: var(--color-muted);
      --accent: var(--color-primary);

      /* Border Radii */
      --radius-xs: 6px;
      --radius-sm: 8px;
      --radius-md: 12px;
      --radius-lg: 16px;
      --radius-xl: 24px;
      --radius-pill: 9999px;
      --radius-full: 9999px;

      /* Typography */
      --font-display: 'Plain Black', 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-sans: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: 'JetBrains Mono', 'SF Mono', Consolas, monospace;
      --ease: cubic-bezier(0.2, 0.8, 0.2, 1);
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }

    body {
      font-family: var(--font-sans);
      background-color: var(--surface-page);
      color: var(--text-primary);
      display: flex;
      height: 100vh;
      overflow: hidden;
      -webkit-font-smoothing: antialiased;
      font-feature-settings: 'cv02', 'cv03', 'cv04', 'cv11';
    }

    /* Restrained Scrollbar */
    ::-webkit-scrollbar { width: 5px; height: 5px; }
    ::-webkit-scrollbar-track { background: transparent; }
    ::-webkit-scrollbar-thumb { background: rgba(58, 58, 58, 0.2); border-radius: 3px; }
    ::-webkit-scrollbar-thumb:hover { background: rgba(58, 58, 58, 0.35); }

    /* Sidebar Navigation */
    .sidebar {
      width: 260px;
      background-color: var(--surface-soft);
      border-right: 1px solid var(--border-hairline);
      display: flex;
      flex-direction: column;
      padding: 18px 14px;
      flex-shrink: 0;
    }

    .brand-row {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 4px 8px 16px 8px;
      border-bottom: 1px solid var(--border-hairline);
      margin-bottom: 16px;
    }

    .brand-mark {
      width: 32px;
      height: 32px;
      border-radius: var(--radius-md);
      background: var(--color-primary);
      border: 1px solid var(--color-primary);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      flex-shrink: 0;
      box-shadow: 0 2px 6px rgba(10, 10, 10, 0.12);
    }

    .brand-mark svg {
      width: 17px;
      height: 17px;
      stroke-width: 1.6;
      stroke: #ffffff;
    }

    .brand-title {
      font-family: var(--font-display);
      font-size: 15px;
      font-weight: 500;
      color: var(--text-primary);
      line-height: 1.2;
      letter-spacing: -0.3px;
    }

    .brand-subtitle {
      font-size: 11px;
      color: var(--text-muted);
      line-height: 1.2;
      margin-top: 2px;
    }

    .nav-group-label {
      font-size: 11px;
      color: var(--text-muted);
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.8px;
      padding: 10px 8px 4px 8px;
    }

    .nav-tabs {
      display: flex;
      flex-direction: column;
      gap: 3px;
      flex: 1;
      overflow-y: auto;
    }

    .nav-btn {
      display: flex;
      align-items: center;
      gap: 10px;
      height: 38px;
      padding: 0 12px;
      border-radius: var(--radius-md);
      background: transparent;
      color: var(--text-secondary);
      border: 1px solid transparent;
      cursor: pointer;
      font-size: 13.5px;
      font-weight: 500;
      text-align: left;
      user-select: none;
      -webkit-tap-highlight-color: transparent;
      transition: background-color 130ms var(--ease), color 130ms var(--ease), transform 100ms cubic-bezier(0.2, 0.8, 0.2, 1), box-shadow 130ms var(--ease);
      width: 100%;
    }

    .nav-btn:hover {
      background: var(--color-surface-card);
      color: var(--text-primary);
    }

    .nav-btn:active {
      transform: scale(0.94);
      background: var(--color-surface-strong);
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.12);
    }

    .nav-btn.active {
      background: var(--color-primary);
      color: #ffffff;
      font-weight: 600;
      border-color: var(--color-primary);
    }

    .nav-btn svg {
      width: 17px;
      height: 17px;
      stroke-width: 1.6;
      color: var(--text-muted);
      flex-shrink: 0;
    }

    .nav-btn.active svg {
      color: #ffffff;
    }

    .nav-badge {
      margin-left: auto;
      font-family: var(--font-mono);
      font-size: 11px;
      font-variant-numeric: tabular-nums;
      padding: 1px 7px;
      border-radius: var(--radius-pill);
      background: var(--color-surface-card);
      color: var(--text-primary);
      border: 1px solid var(--border-hairline);
    }

    /* Sidebar Telemetry Footer */
    .sidebar-footer {
      padding: 12px;
      background: var(--color-surface-card);
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-md);
      margin-top: auto;
      font-size: 11.5px;
    }

    .telemetry-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 4px;
    }
    .telemetry-row:last-child { margin-bottom: 0; }

    .status-indicator {
      display: inline-block;
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--color-success);
      margin-right: 6px;
    }

    /* Main Viewport */
    .main-content {
      flex: 1;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      background-color: var(--surface-page);
    }

    /* Top Bar (Clay top-nav: 64px, surface-soft, ink text) */
    .top-header {
      min-height: 64px;
      border-bottom: 1px solid var(--border-hairline);
      background: var(--surface-soft);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      padding: 8px 28px;
      flex-shrink: 0;
    }

    .header-info {
      min-width: 0;
      flex: 1 1 auto;
    }

    .header-info h1 {
      font-family: var(--font-display);
      font-size: 17px;
      font-weight: 500;
      color: var(--text-primary);
      letter-spacing: -0.4px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .header-breadcrumb {
      font-size: 12px;
      color: var(--text-muted);
      margin-top: 1px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .header-actions {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-shrink: 0;
    }

    /* ==========================================================================
       Clay Tactile Button Interaction: Dark Ink CTAs + Click Shade + Pop Smaller
       ========================================================================== */
    button, .btn-primary, .btn-secondary, .btn-approve, .btn-action-sm, .quick-chip, .preset-pill, .btn-msg-copy {
      user-select: none;
      -webkit-tap-highlight-color: transparent;
      cursor: pointer;
      position: relative;
      transition: background-color 130ms var(--ease),
                  transform 100ms cubic-bezier(0.2, 0.8, 0.2, 1),
                  box-shadow 130ms var(--ease),
                  border-color 130ms var(--ease),
                  filter 130ms var(--ease);
      will-change: transform, box-shadow;
    }

    /* Universal Active / Click State: Pop Out Smaller & Inset Shade */
    button:active,
    .btn-primary:active,
    .btn-secondary:active,
    .btn-approve:active,
    .btn-action-sm:active,
    .quick-chip:active,
    .preset-pill:active,
    .btn-msg-copy:active,
    a.btn-primary:active,
    a.btn-secondary:active {
      transform: scale(0.92) !important;
      filter: brightness(0.88);
    }

    /* Primary Clay Buttons: Dark-navy primary CTAs (#0a0a0a), rounded md (12px) */
    .btn-primary {
      background: var(--color-primary);
      color: var(--color-on-primary);
      border: 1px solid var(--color-primary);
      height: 38px;
      padding: 0 18px;
      border-radius: var(--radius-md);
      font-weight: 600;
      font-size: 13.5px;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      box-shadow: 0 1px 3px rgba(10, 10, 10, 0.08);
      text-decoration: none;
    }

    .btn-primary:hover {
      background: var(--color-primary-active);
      border-color: var(--color-primary-active);
      color: #ffffff;
    }

    .btn-primary:active {
      background: var(--color-primary-active) !important;
      border-color: var(--color-primary-active) !important;
      box-shadow: inset 0 2px 5px rgba(0, 0, 0, 0.6) !important;
    }

    /* Secondary Clay Buttons: Cream button with hairline outline */
    .btn-secondary {
      background: var(--color-canvas);
      color: var(--color-ink);
      border: 1px solid var(--border-hairline);
      height: 38px;
      padding: 0 16px;
      border-radius: var(--radius-md);
      font-weight: 600;
      font-size: 13.5px;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      text-decoration: none;
    }

    .btn-secondary:hover {
      background: var(--color-surface-card);
      border-color: var(--border-subtle);
      color: var(--color-ink);
    }

    .btn-secondary:active {
      background: var(--color-surface-strong) !important;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.15) !important;
    }

    /* Small Action & Approve Buttons */
    .btn-approve, .btn-action-sm {
      background: var(--color-primary);
      color: var(--color-on-primary);
      border: 1px solid var(--color-primary);
      height: 32px;
      padding: 0 12px;
      border-radius: var(--radius-md);
      font-weight: 600;
      font-size: 12px;
      display: inline-flex;
      align-items: center;
      gap: 5px;
      box-shadow: 0 1px 2px rgba(10, 10, 10, 0.08);
      text-decoration: none;
    }

    .btn-approve:hover, .btn-action-sm:hover {
      background: var(--color-primary-active);
      border-color: var(--color-primary-active);
      color: #ffffff;
    }

    .btn-approve:active, .btn-action-sm:active {
      background: var(--color-primary-active) !important;
      box-shadow: inset 0 2px 5px rgba(0, 0, 0, 0.5) !important;
    }

    /* Clay Pill Chips (Pill shape 9999px, cream fill #f5f0e0) */
    .quick-chip {
      background: var(--color-surface-card);
      border: 1px solid var(--border-hairline);
      color: var(--color-ink);
      padding: 6px 14px;
      border-radius: var(--radius-pill);
      font-size: 12.5px;
      font-weight: 500;
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }

    .quick-chip:hover {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
    }

    .quick-chip:active {
      background: var(--color-primary-active) !important;
      color: #ffffff !important;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.4) !important;
    }

    .preset-pill {
      background: var(--color-surface-card);
      border: 1px solid var(--border-hairline);
      color: var(--color-ink);
      padding: 4px 12px;
      border-radius: var(--radius-pill);
      font-size: 12px;
      font-weight: 500;
      display: inline-flex;
      align-items: center;
    }

    .preset-pill:hover {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
    }

    .preset-pill:active {
      background: var(--color-primary-active) !important;
      color: #ffffff !important;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.4) !important;
    }

    /* Dropdown Menus */
    .dropdown {
      position: relative;
      display: inline-block;
    }

    .dropdown-content {
      display: none;
      position: absolute;
      right: 0;
      top: 100%;
      padding-top: 6px;
      background: transparent;
      min-width: 250px;
      z-index: 100;
    }

    .dropdown-menu-inner {
      background: #ffffff;
      box-shadow: 0 12px 32px rgba(10, 10, 10, 0.1);
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      overflow: hidden;
    }

    .dropdown-content a {
      color: var(--text-primary);
      padding: 12px 16px;
      text-decoration: none;
      display: block;
      font-size: 13px;
      cursor: pointer;
      border-bottom: 1px solid var(--border-hairline);
      transition: background-color 120ms var(--ease);
    }

    .dropdown-content a:last-child { border-bottom: none; }
    .dropdown-content a:hover {
      background: var(--color-surface-soft);
    }

    .dropdown:hover .dropdown-content,
    .dropdown.open .dropdown-content { display: block; }

    /* Content Viewport (Cream-tinted canvas #fffaf0) */
    .content-viewport {
      flex: 1;
      overflow-y: auto;
      padding: 28px;
      background: var(--surface-page);
    }

    .tab-section { display: none; }
    .tab-section.active { display: block; }

    /* ==========================================================================
       CLAY.COM HERO & FRONT PAGE (OpenDesignMD Specification)
       ========================================================================== */
    .clay-home-layout {
      max-width: 1200px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 36px;
      padding-bottom: 64px;
    }

    /* Clay Hero Card (Emerald Deck) */
    .clay-hero-card {
      border-radius: var(--radius-xl);
      overflow: hidden;
      border: 1px solid var(--border-hairline);
      box-shadow: 0 12px 40px rgba(10, 10, 10, 0.05);
      background: #ffffff;
      display: flex;
      flex-direction: column;
    }

    /* Emerald Green Hero Deck */
    .clay-hero-deck {
      background: linear-gradient(180deg, #0e4e36 0%, #073422 100%);
      padding: 48px 56px 52px 56px;
      display: grid;
      grid-template-columns: 1.15fr 0.85fr;
      gap: 48px;
      align-items: center;
      color: #ffffff;
      position: relative;
    }

    .clay-hero-headline {
      font-family: var(--font-display);
      font-size: 56px;
      font-weight: 500;
      line-height: 1.05;
      letter-spacing: -2px;
      color: #ffffff;
      margin: 0;
    }

    .clay-hero-right {
      display: flex;
      flex-direction: column;
      gap: 20px;
    }

    .clay-hero-subtext {
      font-family: var(--font-sans);
      font-size: 18px;
      font-weight: 400;
      line-height: 1.5;
      color: rgba(255, 255, 255, 0.92);
      margin: 0;
    }

    .clay-hero-actions {
      display: flex;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
    }

    /* White Pill Button */
    .btn-clay-white {
      background: #ffffff;
      color: #0a0a0a;
      font-family: var(--font-sans);
      font-size: 15px;
      font-weight: 600;
      padding: 13px 24px;
      border-radius: var(--radius-pill);
      border: 1px solid #ffffff;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.15);
      transition: all 0.15s var(--ease);
      text-decoration: none;
    }

    .btn-clay-white:hover {
      transform: translateY(-2px);
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.22);
      background: #fafafa;
    }

    /* Yellow/Chartreuse Pill Button */
    .btn-clay-yellow {
      background: #d4ed31;
      color: #0a0a0a;
      font-family: var(--font-sans);
      font-size: 15px;
      font-weight: 600;
      padding: 13px 24px;
      border-radius: var(--radius-pill);
      border: 1px solid #d4ed31;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.15);
      transition: all 0.15s var(--ease);
      text-decoration: none;
    }

    .btn-clay-yellow:hover {
      transform: translateY(-2px);
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.22);
      background: #dbf23f;
    }

    /* Accent Peach Pill Button */
    .btn-clay-pill-accent {
      background: #ffb084;
      color: #0a0a0a;
      font-family: var(--font-sans);
      font-size: 15px;
      font-weight: 600;
      padding: 13px 24px;
      border-radius: var(--radius-pill);
      border: 1px solid #ffb084;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.15);
      transition: all 0.15s var(--ease);
      text-decoration: none;
    }

    .btn-clay-pill-accent:hover {
      transform: translateY(-2px);
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.22);
      background: #ffbe99;
    }

    .clay-hero-proof {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 12px;
      color: rgba(255, 255, 255, 0.72);
      flex-wrap: wrap;
    }

    .clay-pill-tech {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 11px;
      border-radius: var(--radius-pill);
      background: rgba(255, 255, 255, 0.14);
      color: #ffffff;
      font-size: 11.5px;
      font-weight: 500;
      backdrop-filter: blur(4px);
    }

    .clay-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      display: inline-block;
    }
    .clay-dot.dot-green { background: #22c55e; }
    .clay-dot.dot-blue { background: #38bdf8; }
    .clay-dot.dot-amber { background: #fbbf24; }

    /* Top Navigation Links in Header */
    .top-nav-links {
      display: flex;
      align-items: center;
      gap: 4px;
      margin: 0 auto;
    }

    @media (max-width: 1580px) {
      .top-nav-links { display: none; }
    }

    @media (max-width: 1024px) {
      .clay-hero-deck { grid-template-columns: 1fr; padding: 36px 28px; gap: 24px; }
      .clay-hero-headline { font-size: 38px; }
      .clay-feature-grid { grid-template-columns: 1fr; }
      .clay-carousel-slide { grid-template-columns: 1fr; padding: 28px 24px; gap: 24px; }
    }

    .top-nav-link {
      background: transparent;
      border: 1px solid transparent;
      border-radius: var(--radius-pill);
      padding: 6px 14px;
      font-family: var(--font-sans);
      font-size: 13.5px;
      font-weight: 500;
      color: var(--color-ink);
      cursor: pointer;
      transition: all 0.15s var(--ease);
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }

    .top-nav-link:hover {
      background: var(--color-surface-card);
      border-color: var(--color-hairline);
    }

    .top-nav-link.active {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
      font-weight: 600;
    }

    /* Brand mark in Sidebar */
    .brand-mark-clay {
      width: 36px;
      height: 36px;
      border-radius: var(--radius-md);
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      box-shadow: 0 2px 6px rgba(10, 10, 10, 0.04);
      transition: transform 0.15s var(--ease);
    }

    .brand-mark-clay:hover {
      transform: scale(1.05);
    }

    /* Saturated Feature Cards Grid */
    .clay-feature-grid {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 24px;
    }

    .clay-card {
      border-radius: var(--radius-xl);
      padding: 32px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      min-height: 380px;
      position: relative;
      overflow: hidden;
      transition: transform 0.2s var(--ease), box-shadow 0.2s var(--ease);
      border: 1px solid rgba(0, 0, 0, 0.05);
    }

    .clay-card:hover {
      transform: translateY(-4px);
      box-shadow: 0 16px 36px rgba(10, 10, 10, 0.08);
    }

    .clay-card-lavender {
      background-color: var(--brand-lavender);
      color: var(--color-ink);
    }

    .clay-card-pink {
      background-color: var(--brand-pink);
      color: #ffffff;
    }

    .clay-card-teal {
      background-color: var(--brand-teal);
      color: #ffffff;
    }

    .clay-card-peach {
      background-color: var(--brand-peach);
      color: var(--color-ink);
    }

    .clay-card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
    }

    .clay-card-tag {
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 1.5px;
      text-transform: uppercase;
      opacity: 0.85;
    }

    .clay-card-badge {
      font-family: var(--font-mono);
      font-size: 11px;
      font-weight: 600;
      padding: 3px 10px;
      border-radius: var(--radius-pill);
      background: rgba(255, 255, 255, 0.4);
      color: inherit;
    }

    .clay-card-pink .clay-card-badge,
    .clay-card-teal .clay-card-badge {
      background: rgba(255, 255, 255, 0.18);
    }

    .clay-card-title {
      font-family: var(--font-display);
      font-size: 26px;
      font-weight: 500;
      line-height: 1.15;
      letter-spacing: -0.5px;
      margin: 0 0 10px 0;
    }

    .clay-card-desc {
      font-size: 14.5px;
      line-height: 1.55;
      margin-bottom: 20px;
      opacity: 0.9;
    }

    .clay-card-preview {
      background: #ffffff;
      color: var(--color-ink);
      border-radius: var(--radius-lg);
      padding: 18px;
      border: 1px solid rgba(0, 0, 0, 0.08);
      margin-bottom: 22px;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.04);
      flex: 1;
      display: flex;
      flex-direction: column;
      justify-content: center;
    }

    .clay-card-teal .clay-card-preview {
      background: #0f2424;
      color: #ffffff;
      border-color: rgba(255, 255, 255, 0.1);
    }

    .clay-card-cta {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 12px 20px;
      border-radius: var(--radius-md);
      font-family: var(--font-sans);
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      border: none;
      transition: all 0.15s var(--ease);
      width: fit-content;
      text-decoration: none;
    }

    .btn-card-dark {
      background: var(--color-primary);
      color: #ffffff;
    }
    .btn-card-dark:hover {
      background: var(--color-primary-active);
    }

    .btn-card-white {
      background: #ffffff;
      color: var(--color-ink);
    }
    .btn-card-white:hover {
      background: #fafafa;
    }

    /* Uber Tactile Physics: Scale 0.92 with inset shadow on active press */
    .btn-primary:active,
    .btn-secondary:active,
    .btn-clay-white:active,
    .btn-clay-yellow:active,
    .btn-clay-pill-accent:active,
    .btn-carousel-pill:active,
    .btn-card-dark:active,
    .btn-card-white:active,
    .quick-chip:active,
    .nav-btn:active,
    .top-nav-link:active {
      transform: scale(0.92) !important;
      box-shadow: inset 0 3px 6px rgba(0, 0, 0, 0.45) !important;
    }

    /* ==========================================================================
       CLAY INTERACTIVE FEATURE CAROUSEL & MARKET MATCHER
       ========================================================================== */
    .clay-carousel-section {
      display: flex;
      flex-direction: column;
      gap: 16px;
      margin-top: 10px;
    }

    .carousel-header-row {
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      flex-wrap: wrap;
      gap: 14px;
    }

    .carousel-nav-group {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .btn-carousel-pill {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-pill);
      padding: 8px 18px;
      font-family: var(--font-sans);
      font-size: 13px;
      font-weight: 600;
      color: var(--color-ink);
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      box-shadow: 0 2px 6px rgba(10, 10, 10, 0.04);
      transition: all 0.15s var(--ease);
    }

    .btn-carousel-pill:hover {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
    }

    .btn-carousel-pill:active {
      transform: scale(0.92) !important;
      box-shadow: inset 0 3px 6px rgba(0, 0, 0, 0.45) !important;
    }

    .clay-carousel-viewport {
      width: 100%;
      overflow: hidden;
      border-radius: var(--radius-xl);
      border: 1px solid var(--border-hairline);
      box-shadow: 0 8px 30px rgba(10, 10, 10, 0.05);
      background: #ffffff;
      position: relative;
    }

    .clay-carousel-track {
      display: flex;
      transition: transform 0.5s cubic-bezier(0.2, 0.8, 0.2, 1);
      width: 100%;
    }

    .clay-carousel-slide {
      min-width: 100%;
      box-sizing: border-box;
      padding: 44px 52px;
      display: grid;
      grid-template-columns: 1.15fr 0.85fr;
      gap: 44px;
      align-items: center;
      position: relative;
      overflow: hidden;
    }

    .carousel-slide-lavender {
      background: linear-gradient(135deg, #f5efff 0%, #ece2fc 100%);
    }

    .carousel-slide-mint {
      background: linear-gradient(135deg, #eefbf7 0%, #dbf5ec 100%);
    }

    .carousel-slide-peach {
      background: linear-gradient(135deg, #fff7ed 0%, #feecd6 100%);
    }

    .carousel-slide-pink {
      background: linear-gradient(135deg, #fff0f5 0%, #fde2ec 100%);
    }

    .carousel-slide-left {
      display: flex;
      flex-direction: column;
      gap: 16px;
    }

    .carousel-slide-badge {
      font-family: var(--font-mono);
      font-size: 11px;
      font-weight: 700;
      padding: 3px 10px;
      border-radius: var(--radius-pill);
      display: inline-flex;
      align-items: center;
      gap: 6px;
      width: fit-content;
    }

    .carousel-slide-title {
      font-family: var(--font-display);
      font-size: 32px;
      font-weight: 500;
      line-height: 1.15;
      letter-spacing: -1px;
      color: var(--color-ink);
      margin: 0;
    }

    .carousel-slide-desc {
      font-family: var(--font-sans);
      font-size: 15.5px;
      line-height: 1.55;
      color: var(--color-body);
      margin: 0;
    }

    .carousel-benefit-chips {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }

    .carousel-chip {
      font-size: 12px;
      font-weight: 600;
      padding: 5px 12px;
      border-radius: var(--radius-pill);
      background: #ffffff;
      border: 1px solid rgba(10, 10, 10, 0.08);
      color: var(--color-ink);
      display: inline-flex;
      align-items: center;
      gap: 6px;
      box-shadow: 0 2px 6px rgba(10, 10, 10, 0.03);
    }

    .carousel-slide-right {
      display: flex;
      flex-direction: column;
      justify-content: center;
    }

    .carousel-demo-card {
      background: #ffffff;
      border-radius: var(--radius-lg);
      padding: 22px;
      border: 1px solid rgba(10, 10, 10, 0.08);
      box-shadow: 0 6px 20px rgba(10, 10, 10, 0.06);
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .carousel-dots-row {
      display: flex;
      justify-content: center;
      align-items: center;
      gap: 8px;
      margin-top: 14px;
    }

    .carousel-dot {
      height: 8px;
      width: 8px;
      border-radius: var(--radius-pill);
      background: rgba(10, 10, 10, 0.2);
      cursor: pointer;
      transition: all 0.25s var(--ease);
      border: none;
      padding: 0;
    }

    .carousel-dot.active {
      width: 28px;
      background: var(--color-primary);
    }

    /* Market Demand Matcher Grid */
    .market-matcher-box {
      background: #ffffff;
      border-radius: var(--radius-xl);
      padding: 32px;
      border: 1px solid var(--border-hairline);
      box-shadow: 0 4px 20px rgba(10, 10, 10, 0.04);
      margin-top: 16px;
    }

    .btn-category-filter {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-pill);
      padding: 6px 14px;
      font-family: var(--font-sans);
      font-size: 12px;
      font-weight: 600;
      color: var(--color-ink);
      cursor: pointer;
      box-shadow: 0 1px 3px rgba(10, 10, 10, 0.04);
      transition: all 0.15s var(--ease);
    }

    .btn-category-filter:hover {
      border-color: var(--color-primary);
      color: var(--color-primary);
    }

    .btn-category-filter:active {
      transform: scale(0.92) !important;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.35) !important;
    }

    .btn-category-filter.active {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
    }

    .matcher-card-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 20px;
      margin-top: 20px;
    }

    .matcher-card {
      background: var(--color-surface-soft);
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      padding: 22px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 16px;
      transition: transform 0.15s var(--ease), box-shadow 0.15s var(--ease);
    }

    .matcher-card:hover {
      transform: translateY(-3px);
      box-shadow: 0 8px 24px rgba(10, 10, 10, 0.08);
      background: #ffffff;
      border-color: var(--color-primary);
    }

    .matcher-card-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 10px;
    }

    .matcher-fit-badge {
      font-family: var(--font-mono);
      font-size: 10.5px;
      font-weight: 700;
      padding: 2px 9px;
      border-radius: var(--radius-pill);
      background: #ecfdf5;
      color: #065f46;
      border: 1px solid #a7f3d0;
    }

    .matcher-feature-tag {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-left: 3px solid var(--brand-teal);
      border-radius: var(--radius-md);
      padding: 10px 12px;
    }

    .matcher-footer-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding-top: 12px;
      border-top: 1px solid var(--border-hairline);
      flex-wrap: wrap;
    }

    /* Features List in Settings */
    .feature-manager-item {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-md);
      padding: 16px;
      margin-bottom: 12px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      position: relative;
    }

    .feature-manager-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding-bottom: 8px;
      border-bottom: 1px solid var(--border-hairline);
    }

    .feature-index-badge {
      font-family: var(--font-mono);
      font-size: 11px;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: var(--radius-pill);
      background: var(--color-surface-card);
      color: var(--color-ink);
      border: 1px solid var(--border-hairline);
    }

    .btn-remove-feature {
      background: var(--color-canvas);
      border: 1px solid var(--border-hairline);
      color: var(--text-muted);
      width: 26px;
      height: 26px;
      border-radius: var(--radius-sm);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 12px;
      cursor: pointer;
    }

    .btn-remove-feature:hover {
      background: #fee2e2;
      color: #991b1b;
      border-color: #fca5a5;
    }

    .feature-manager-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }

    @media (max-width: 720px) {
      .feature-manager-grid { grid-template-columns: 1fr; }
    }

    .clay-field-label {
      display: block;
      font-size: 11.5px;
      font-weight: 600;
      color: var(--text-secondary);
      margin-bottom: 4px;
    }

    .clay-input, .clay-textarea {
      width: 100%;
      background: var(--color-canvas);
      border: 1px solid var(--border-hairline);
      color: var(--text-primary);
      padding: 8px 12px;
      border-radius: var(--radius-sm);
      font-size: 13px;
      font-family: inherit;
      outline: none;
      transition: border-color 140ms var(--ease), background 140ms var(--ease);
    }

    .clay-input:focus, .clay-textarea:focus {
      background: #ffffff;
      border-color: var(--color-primary);
      box-shadow: 0 0 0 1px var(--color-primary);
    }

    /* Analytics KPI Grid & Badges */
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 16px;
    }

    .kpi-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 10px;
    }

    .kpi-badge {
      font-family: var(--font-mono);
      font-size: 10px;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: var(--radius-pill);
      background: rgba(255, 255, 255, 0.72);
      color: var(--color-ink);
      border: 1px solid rgba(10, 10, 10, 0.1);
    }

    .kpi-sub {
      font-size: 12px;
      margin-top: 6px;
      opacity: 0.9;
    }

    .badge-green { background: #ecfdf5; color: #065f46; border-color: #a7f3d0; }
    .badge-lavender { background: #f3e8ff; color: #5b21b6; border-color: #ddd6fe; }
    .badge-amber { background: #fef3c7; color: #92400e; border-color: #fde68a; }
    .badge-mint { background: var(--brand-mint); color: #064e3b; padding: 3px 9px; border-radius: var(--radius-pill); border: 1px solid rgba(10,10,10,0.08); }
    .badge-OPENED { background: #ecfdf5; color: #065f46; border-color: #a7f3d0; }
    .badge-POSITIVE_REPLY { background: #dcfce7; color: #166534; border-color: #86efac; }
    .badge-QUEUED { background: var(--color-surface-card); color: var(--text-secondary); }

    /* 1. CHAT TAB */
    .chat-layout {
      display: flex;
      flex-direction: column;
      height: calc(100vh - 120px);
      max-width: 1080px;
      margin: 0 auto;
    }

    .chat-container {
      flex: 1;
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-xl);
      display: flex;
      flex-direction: column;
      overflow: hidden;
      box-shadow: 0 2px 12px rgba(10, 10, 10, 0.03);
    }

    .chat-hero-banner {
      background: var(--surface-soft);
      border-bottom: 1px solid var(--border-hairline);
      padding: 16px 22px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .chat-hero-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }

    .chat-hero-title {
      font-family: var(--font-display);
      font-size: 14.5px;
      font-weight: 500;
      color: var(--text-primary);
      display: flex;
      align-items: center;
      gap: 10px;
      letter-spacing: -0.2px;
    }

    .chat-hero-subtitle {
      font-size: 13px;
      color: var(--text-secondary);
      line-height: 1.5;
    }

    .quick-chips-row {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }

    /* Chat Messages Stream */
    .chat-messages {
      flex: 1;
      padding: 24px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 18px;
      background: #ffffff;
    }

    .message-wrapper {
      display: flex;
      gap: 12px;
      max-width: 88%;
    }

    .message-wrapper.agent-wrap {
      align-self: flex-start;
      max-width: 88%;
    }

    .message-wrapper.user-wrap {
      align-self: flex-end;
      flex-direction: row-reverse;
      max-width: 75%;
    }

    .msg-avatar {
      width: 32px;
      height: 32px;
      border-radius: var(--radius-md);
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      margin-top: 2px;
      background: var(--color-primary);
      border: 1px solid var(--color-primary);
      color: #ffffff;
    }

    .msg-avatar svg {
      width: 17px;
      height: 17px;
      stroke-width: 1.6;
      stroke: #ffffff;
    }

    .message-bubble {
      border-radius: var(--radius-lg);
      padding: 14px 18px;
      font-size: 13.5px;
      line-height: 1.6;
    }

    .message.agent {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      color: var(--text-primary);
      box-shadow: 0 1px 4px rgba(10, 10, 10, 0.04);
      border-radius: 16px 16px 16px 4px;
    }

    .message.user {
      background: var(--color-primary);
      color: #ffffff;
      border: 1px solid var(--color-primary);
      border-radius: 16px 16px 4px 16px;
    }

    .message-header-meta {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-bottom: 8px;
      font-size: 11.5px;
      color: var(--text-muted);
      border-bottom: 1px solid var(--border-hairline);
      padding-bottom: 6px;
    }

    .message-sender-name {
      font-weight: 600;
      color: var(--text-primary);
    }

    .message-grounding-tag {
      font-family: var(--font-mono);
      font-size: 10px;
      color: var(--brand-teal);
      background: var(--brand-mint);
      padding: 2px 8px;
      border-radius: var(--radius-pill);
      font-weight: 600;
    }

    .message-actions-bar {
      margin-top: 12px;
      display: flex;
      align-items: center;
      gap: 8px;
      padding-top: 8px;
      border-top: 1px solid var(--border-hairline);
    }

    .btn-msg-copy {
      background: var(--color-surface-card);
      border: 1px solid var(--border-hairline);
      color: var(--text-secondary);
      padding: 4px 10px;
      border-radius: var(--radius-sm);
      font-size: 11.5px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      transition: background-color 120ms var(--ease), color 120ms var(--ease), transform 100ms var(--ease);
    }

    .btn-msg-copy:hover {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
    }

    .btn-msg-copy:active {
      transform: scale(0.92) !important;
      background: var(--color-primary-active) !important;
      box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.3) !important;
    }

    /* Thinking State */
    .thinking-card {
      background: var(--surface-soft);
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      padding: 14px 18px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }

    .thinking-indicator-row {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 13px;
      color: var(--text-secondary);
    }

    .thinking-spinner {
      width: 14px;
      height: 14px;
      border: 2px solid var(--border-hairline);
      border-top-color: var(--color-primary);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }

    @keyframes spin { to { transform: rotate(360deg); } }

    .thinking-steps-progress {
      display: flex;
      gap: 6px;
      margin-top: 2px;
    }

    .thinking-step-pill {
      font-family: var(--font-mono);
      font-size: 10.5px;
      padding: 3px 8px;
      border-radius: var(--radius-pill);
      background: var(--color-surface-card);
      color: var(--text-muted);
      border: 1px solid var(--border-hairline);
    }

    .thinking-step-pill.active {
      color: #ffffff;
      border-color: var(--color-primary);
      background: var(--color-primary);
    }

    /* Chat Input Bar */
    .chat-input-bar {
      padding: 14px 20px;
      background: #ffffff;
      border-top: 1px solid var(--border-hairline);
      display: flex;
      gap: 10px;
      align-items: center;
    }

    .input-wrapper {
      flex: 1;
      position: relative;
      display: flex;
      align-items: center;
    }

    .chat-input {
      width: 100%;
      background: var(--color-canvas);
      border: 1px solid var(--border-hairline);
      color: var(--text-primary);
      padding: 10px 14px;
      padding-right: 80px;
      border-radius: var(--radius-md);
      font-size: 14px;
      font-family: inherit;
      outline: none;
      transition: border-color 140ms var(--ease), background 140ms var(--ease);
    }

    .chat-input:focus {
      background: #ffffff;
      border-color: var(--color-primary);
      box-shadow: 0 0 0 1px var(--color-primary);
    }

    .input-kbd-hint {
      position: absolute;
      right: 12px;
      font-family: var(--font-mono);
      font-size: 10.5px;
      color: var(--text-muted);
      background: var(--color-surface-card);
      padding: 2px 6px;
      border-radius: var(--radius-xs);
      border: 1px solid var(--border-hairline);
      pointer-events: none;
    }

    /* 2. COMPANY DISCOVERY TAB */
    .discovery-container {
      max-width: 1080px;
      margin: 0 auto;
    }

    .search-console-card {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-xl);
      padding: 24px;
      margin-bottom: 24px;
      box-shadow: 0 2px 10px rgba(10, 10, 10, 0.03);
    }

    .search-input-row {
      display: flex;
      gap: 10px;
    }

    .search-input-row input {
      flex: 1;
      background: var(--color-canvas);
      border: 1px solid var(--border-hairline);
      color: var(--text-primary);
      padding: 10px 14px;
      border-radius: var(--radius-md);
      font-size: 14px;
      outline: none;
      transition: border-color 140ms var(--ease), background 140ms var(--ease);
    }

    .search-input-row input:focus {
      background: #ffffff;
      border-color: var(--color-primary);
      box-shadow: 0 0 0 1px var(--color-primary);
    }

    .search-presets-row {
      margin-top: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
    }

    .preset-links-group {
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 12.5px;
      color: var(--text-muted);
    }

    .toggle-control {
      display: flex;
      align-items: center;
      gap: 6px;
      cursor: pointer;
      font-size: 12.5px;
      color: var(--text-secondary);
      user-select: none;
      background: var(--color-surface-card);
      padding: 5px 12px;
      border-radius: var(--radius-pill);
      border: 1px solid var(--border-hairline);
    }

    .prospect-card {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      padding: 20px;
      margin-bottom: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      box-shadow: 0 1px 4px rgba(10, 10, 10, 0.03);
      transition: border-color 140ms var(--ease), box-shadow 140ms var(--ease);
    }

    .prospect-card:hover {
      border-color: var(--color-primary);
      box-shadow: 0 6px 18px rgba(10, 10, 10, 0.06);
    }

    /* 3. LEADS & PIPELINE TAB */
    .pipeline-container {
      max-width: 1080px;
      margin: 0 auto;
    }

    /* Clay Saturated Single-Color Feature Cards for KPIs */
    .kpi-stats-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }

    .kpi-card {
      border-radius: var(--radius-xl);
      padding: 24px;
      box-shadow: 0 2px 8px rgba(10, 10, 10, 0.04);
      transition: transform 120ms var(--ease), box-shadow 120ms var(--ease);
      border: 1px solid transparent;
      position: relative;
    }

    .kpi-card:hover {
      transform: translateY(-2px);
      box-shadow: 0 8px 20px rgba(10, 10, 10, 0.08);
    }

    /* Card 1: Lavender */
    .kpi-card:nth-child(1) {
      background: var(--brand-lavender);
      color: var(--color-ink);
      border-color: rgba(10, 10, 10, 0.06);
    }
    .kpi-card:nth-child(1) .kpi-label,
    .kpi-card:nth-child(1) .kpi-subtext {
      color: #3a3a3a;
    }
    .kpi-card:nth-child(1) .kpi-value {
      color: #0a0a0a;
    }

    /* Card 2: Peach */
    .kpi-card:nth-child(2) {
      background: var(--brand-peach);
      color: var(--color-ink);
      border-color: rgba(10, 10, 10, 0.06);
    }
    .kpi-card:nth-child(2) .kpi-label,
    .kpi-card:nth-child(2) .kpi-subtext {
      color: #3a3a3a;
    }
    .kpi-card:nth-child(2) .kpi-value {
      color: #0a0a0a !important;
    }

    /* Card 3: Deep Teal */
    .kpi-card:nth-child(3) {
      background: var(--brand-teal);
      color: var(--color-on-dark);
      border-color: #1a3a3a;
    }
    .kpi-card:nth-child(3) .kpi-label,
    .kpi-card:nth-child(3) .kpi-subtext {
      color: rgba(255, 255, 255, 0.85);
    }
    .kpi-card:nth-child(3) .kpi-value {
      color: #ffffff;
    }

    /* Card 4: Hot Pink */
    .kpi-card:nth-child(4) {
      background: var(--brand-pink);
      color: var(--color-on-primary);
      border-color: #ff4d8b;
    }
    .kpi-card:nth-child(4) .kpi-label,
    .kpi-card:nth-child(4) .kpi-subtext {
      color: rgba(255, 255, 255, 0.85);
    }
    .kpi-card:nth-child(4) .kpi-value {
      color: #ffffff;
    }

    .kpi-label {
      font-family: var(--font-display);
      font-size: 13px;
      font-weight: 500;
      margin-bottom: 8px;
      display: flex;
      justify-content: space-between;
    }

    .kpi-value {
      font-size: 32px;
      font-weight: 600;
      font-family: var(--font-mono);
      font-variant-numeric: tabular-nums;
      line-height: 1.1;
    }

    .kpi-subtext {
      font-size: 11.5px;
      margin-top: 6px;
    }

    .pipeline-filter-bar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 18px;
    }

    .search-filter-input {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      color: var(--text-primary);
      padding: 8px 14px;
      border-radius: var(--radius-md);
      font-size: 13px;
      outline: none;
      min-width: 280px;
      transition: border-color 140ms var(--ease), box-shadow 140ms var(--ease);
    }

    .search-filter-input:focus {
      border-color: var(--color-primary);
      box-shadow: 0 0 0 1px var(--color-primary);
    }

    .lead-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
      gap: 16px;
    }

    .lead-card {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      padding: 18px;
      cursor: pointer;
      box-shadow: 0 1px 4px rgba(10, 10, 10, 0.03);
      transition: border-color 140ms var(--ease), box-shadow 140ms var(--ease);
    }

    .lead-card:hover {
      border-color: var(--color-primary);
      box-shadow: 0 6px 18px rgba(10, 10, 10, 0.06);
    }

    .lead-card.selected {
      border-color: var(--color-primary);
      background: var(--surface-soft);
      box-shadow: 0 0 0 1px var(--color-primary);
    }

    .lead-card-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      margin-bottom: 14px;
    }

    .lead-company-avatar {
      width: 36px;
      height: 36px;
      border-radius: var(--radius-md);
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 600;
      font-size: 13px;
      color: #ffffff;
      flex-shrink: 0;
      margin-right: 12px;
      background: var(--color-primary);
      border: 1px solid var(--color-primary);
    }

    .lead-cadence-meter {
      margin-top: 14px;
      padding-top: 10px;
      border-top: 1px solid var(--border-hairline);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }

    .cadence-progress-track {
      height: 4px;
      background: var(--color-surface-card);
      border-radius: 2px;
      overflow: hidden;
    }

    .cadence-progress-fill {
      height: 100%;
      background: var(--color-primary);
      border-radius: 2px;
    }

    /* 4. RAG DOSSIER & SEQUENCE TAB */
    .dossier-layout-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 18px;
    }

    @media (max-width: 960px) {
      .dossier-layout-grid { grid-template-columns: 1fr; }
    }

    .panel-box {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-xl);
      padding: 24px;
      margin-bottom: 18px;
      box-shadow: 0 1px 4px rgba(10, 10, 10, 0.03);
    }

    .panel-title {
      font-family: var(--font-display);
      font-size: 14.5px;
      font-weight: 500;
      color: var(--text-primary);
      margin-bottom: 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      letter-spacing: -0.2px;
    }

    /* Email Preview Card */
    .email-preview-card {
      background: var(--surface-soft);
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      padding: 16px;
      margin-bottom: 14px;
    }

    .email-preview-card.awaiting-card {
      border-color: var(--color-warning);
    }

    .email-header-table {
      font-size: 12.5px;
      color: var(--text-secondary);
      margin-bottom: 12px;
      border-bottom: 1px solid var(--border-hairline);
      padding-bottom: 8px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }

    .email-body-text {
      white-space: pre-wrap;
      font-size: 13.5px;
      color: var(--text-primary);
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      padding: 14px;
      border-radius: var(--radius-md);
      line-height: 1.6;
    }

    .evidence-pill-box {
      font-size: 12px;
      color: var(--text-secondary);
      margin-top: 10px;
      padding: 6px 10px;
      border-radius: var(--radius-sm);
      background: var(--color-surface-card);
    }

    /* Badges (Clay badge-pill: pill 9999px) */
    .badge {
      font-family: var(--font-mono);
      font-size: 11px;
      font-weight: 600;
      padding: 3px 10px;
      border-radius: var(--radius-pill);
      display: inline-flex;
      align-items: center;
      gap: 4px;
      border: 1px solid var(--border-hairline);
      background: var(--color-surface-card);
      color: var(--text-primary);
    }

    .badge-NEW { background: var(--color-surface-card); color: var(--text-secondary); }
    .badge-AWAITING_APPROVAL {
      background: var(--brand-peach);
      color: var(--color-ink);
      border-color: rgba(10, 10, 10, 0.12);
      font-weight: 600;
    }
    .badge-IN_SEQUENCE {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
      font-weight: 600;
    }
    .badge-ESCALATED {
      background: var(--brand-pink);
      color: #ffffff;
      border-color: var(--brand-pink);
    }
    .badge-PAUSED { background: var(--color-surface-card); color: var(--text-muted); }
    .badge-STOPPED { background: var(--color-surface-card); color: var(--text-muted); }
    .badge-COMPLETED {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
      font-weight: 600;
    }
    .badge-SENT {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
      font-weight: 600;
    }
    .badge-LIVE {
      background: var(--color-primary);
      color: #ffffff;
      border-color: var(--color-primary);
      font-weight: 600;
    }
    .badge-DEMO {
      background: var(--color-surface-card);
      color: var(--text-secondary);
    }

    /* Warning & Error Boxes */
    .warning-box {
      background: #fef3c7;
      border: 1px solid #fcd34d;
      color: #92400e;
      padding: 12px 16px;
      border-radius: var(--radius-md);
      margin-bottom: 14px;
      font-size: 13px;
    }

    .error-box {
      background: #fee2e2;
      border: 1px solid #fca5a5;
      color: #991b1b;
      padding: 12px 16px;
      border-radius: var(--radius-md);
      margin-bottom: 14px;
      font-size: 13px;
    }

    .source-link {
      color: var(--color-primary);
      text-decoration: underline;
      text-underline-offset: 3px;
      font-size: 12.5px;
      font-weight: 500;
      display: inline-block;
    }
    .source-link:hover { color: var(--color-muted); }

    /* 5. SETTINGS TAB */
    .form-group { margin-bottom: 18px; }
    .form-group label {
      display: block;
      font-size: 12.5px;
      font-weight: 600;
      color: var(--text-secondary);
      margin-bottom: 6px;
    }

    .form-group input, .form-group textarea {
      width: 100%;
      background: var(--color-canvas);
      border: 1px solid var(--border-hairline);
      color: var(--text-primary);
      padding: 10px 14px;
      border-radius: var(--radius-md);
      font-size: 13.5px;
      font-family: inherit;
      outline: none;
      transition: border-color 140ms var(--ease), background 140ms var(--ease);
    }

    .form-group input:focus, .form-group textarea:focus {
      background: #ffffff;
      border-color: var(--color-primary);
      box-shadow: 0 0 0 1px var(--color-primary);
    }

    /* 6. LOGS TAB */
    .table-container {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      border-radius: var(--radius-lg);
      overflow: hidden;
      margin-top: 16px;
      box-shadow: 0 1px 4px rgba(10, 10, 10, 0.03);
    }

    table { width: 100%; border-collapse: collapse; font-size: 13px; }

    th {
      background: var(--surface-soft);
      text-align: left;
      padding: 12px 16px;
      color: var(--text-muted);
      font-weight: 600;
      border-bottom: 1px solid var(--border-hairline);
      font-size: 11.5px;
      font-family: var(--font-mono);
    }

    td {
      padding: 14px 16px;
      border-bottom: 1px solid var(--border-hairline);
      vertical-align: top;
      background: #ffffff;
    }

    tr:last-child td { border-bottom: none; }
    tr:hover td { background: var(--color-surface-soft); }

    .reasoning-cell {
      color: var(--text-secondary);
      line-height: 1.5;
      font-size: 13px;
    }

    /* Modals System (Clay radius xl 24px) */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(10, 10, 10, 0.45);
      backdrop-filter: blur(4px);
      display: none;
      align-items: center;
      justify-content: center;
      z-index: 1000;
    }

    .modal-backdrop.open { display: flex; }

    .modal {
      background: #ffffff;
      border: 1px solid var(--border-hairline);
      width: 520px;
      max-width: 90vw;
      border-radius: var(--radius-xl);
      padding: 24px;
      color: var(--text-primary);
      box-shadow: 0 20px 48px rgba(10, 10, 10, 0.14);
    }

    .modal-actions {
      display: flex;
      justify-content: flex-end;
      gap: 10px;
      margin-top: 24px;
    }

    /* Spotlight Command Palette */
    .spotlight-modal {
      width: 580px;
      padding: 0;
      overflow: hidden;
    }

    .spotlight-search-bar {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 14px 18px;
      border-bottom: 1px solid var(--border-hairline);
      background: var(--surface-soft);
    }

    .spotlight-input {
      flex: 1;
      background: transparent;
      border: none;
      color: var(--text-primary);
      font-size: 14.5px;
      outline: none;
      font-family: inherit;
    }

    .spotlight-list {
      max-height: 320px;
      overflow-y: auto;
      padding: 8px;
      background: #ffffff;
    }

    .spotlight-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 10px 14px;
      border-radius: var(--radius-md);
      cursor: pointer;
      color: var(--text-primary);
      font-size: 13.5px;
      transition: background-color 100ms var(--ease);
    }

    .spotlight-item:hover, .spotlight-item.highlighted {
      background: var(--color-surface-card);
      color: var(--color-ink);
    }

    .spotlight-badge {
      font-family: var(--font-mono);
      font-size: 11px;
      color: var(--text-muted);
      background: var(--color-surface-soft);
      padding: 2px 8px;
      border-radius: var(--radius-pill);
      border: 1px solid var(--border-hairline);
    }

    /* Floating Toast */
    .toast-container {
      position: fixed;
      bottom: 24px;
      right: 24px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      z-index: 2000;
      pointer-events: none;
    }

    .toast {
      background: var(--color-primary);
      border: 1px solid var(--color-primary);
      color: #ffffff;
      padding: 12px 18px;
      border-radius: var(--radius-md);
      font-size: 13px;
      font-weight: 500;
      box-shadow: 0 8px 24px rgba(10, 10, 10, 0.2);
      display: flex;
      align-items: center;
      gap: 10px;
      pointer-events: auto;
    }
  </style>
</head>
<body>

  <!-- Toast Notification Host -->
  <div class="toast-container" id="toast-container"></div>

  <!-- Sidebar -->
  <div class="sidebar">
    <div class="brand-row">
      <div class="brand-mark-clay" onclick="switchTab('home')" style="cursor:pointer;" title="SalesAgentic AI Platform">
        <svg width="28" height="28" viewBox="0 0 36 36" fill="none">
          <circle cx="18" cy="18" r="16" fill="#0a0a0a"/>
          <path d="M10 18 L16 24 L26 12" stroke="#22c55e" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
          <circle cx="26" cy="12" r="2.5" fill="#facc15"/>
        </svg>
      </div>
      <div>
        <div class="brand-title" style="display:flex; align-items:center; gap:6px;">
          <span style="font-family:'Plain Black', 'Inter', sans-serif; font-size:17px; font-weight:700; letter-spacing:-0.5px;">SalesAgentic</span>
          <span style="font-size:10px; font-weight:700; padding:1px 6px; border-radius:9999px; background:var(--brand-teal); color:#ffffff; font-family:var(--font-mono);">AI</span>
        </div>
        <div class="brand-subtitle">Autonomous GTM &amp; Outbound Engine</div>
      </div>
    </div>

    <div class="nav-group-label">Platform</div>
    <div class="nav-tabs">
      <button class="nav-btn active" onclick="switchTab('home')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path><polyline points="9 22 9 12 15 12 15 22"></polyline></svg>
        <span>Overview</span>
      </button>
      <button class="nav-btn" onclick="switchTab('chat')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>
        <span>Chat &amp; Console</span>
      </button>
      <button class="nav-btn" onclick="switchTab('discovery')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><rect x="2" y="7" width="20" height="14" rx="2" ry="2"></rect><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"></path></svg>
        <span>Company discovery</span>
      </button>
      <button class="nav-btn" onclick="switchTab('leads')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>
        <span>Leads &amp; pipeline</span>
        <span class="nav-badge" id="sidebar-leads-count">0</span>
      </button>
      <button class="nav-btn" onclick="switchTab('detail')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
        <span>RAG sequence</span>
      </button>
      <button class="nav-btn" onclick="switchTab('analytics')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><line x1="18" y1="20" x2="18" y2="10"></line><line x1="12" y1="20" x2="12" y2="4"></line><line x1="6" y1="20" x2="6" y2="14"></line></svg>
        <span>Email analytics</span>
      </button>

      <div class="nav-group-label" style="margin-top:12px;">Configuration</div>
      <button class="nav-btn" onclick="switchTab('settings')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>
        <span>Product settings</span>
      </button>
      <button class="nav-btn" onclick="switchTab('logs')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><polyline points="4 17 10 11 4 5"></polyline><line x1="12" y1="19" x2="20" y2="19"></line></svg>
        <span>Decision logs</span>
      </button>
    </div>

    <div class="sidebar-footer">
      <div class="telemetry-row">
        <span style="display:flex; align-items:center;">
          <span class="status-indicator"></span>Local Ollama
        </span>
        <span style="color:var(--semantic-positive); font-family:var(--font-mono); font-size:11px;" id="ollama-status-text">Connected</span>
      </div>
      <div class="telemetry-row" style="color:var(--text-muted); font-size:11px;">
        <span id="ollama-model-text">Model: llama3</span>
        <span>DuckDuckGo RAG</span>
      </div>
    </div>
  </div>

  <!-- Main Viewport -->
  <div class="main-content">
    <div class="top-header">
      <div class="header-info">
        <h1 id="view-title">Overview</h1>
        <div class="header-breadcrumb" id="header-breadcrumb">Autonomous GTM &amp; Outbound Engine: DuckDuckGo RAG, Feature-Fit Matching, 1-Click Dispatch</div>
      </div>

      <div class="top-nav-links">
        <button class="top-nav-link active" onclick="switchTab('home')">Overview</button>
        <button class="top-nav-link" onclick="switchTab('chat')">Chat Agent</button>
        <button class="top-nav-link" onclick="switchTab('discovery')">Company Recon</button>
        <button class="top-nav-link" onclick="switchTab('leads')">Pipeline</button>
        <button class="top-nav-link" onclick="switchTab('detail')">RAG Sequence</button>
        <button class="top-nav-link" onclick="switchTab('analytics')">Analytics</button>
        <button class="top-nav-link" onclick="switchTab('settings')">Settings</button>
        <button class="top-nav-link" onclick="switchTab('logs')">Logs</button>
      </div>

      <div class="header-actions">
        <button class="btn-secondary" onclick="openSpotlightModal()" title="Search commands (Cmd+K)">
          <span>Commands</span>
          <span style="font-family:var(--font-mono); font-size:10px; color:var(--text-muted); background:var(--surface-deep); padding:1px 4px; border-radius:3px;">⌘K</span>
        </button>

        <button class="btn-secondary" id="sound-toggle-btn" onclick="SoundFX.toggle()" title="Toggle subtle sound feedback">
          <span>Audio</span>
        </button>

        <!-- Demo Profiles -->
        <div class="dropdown" id="demo-dropdown">
          <button class="btn-secondary" onclick="toggleDemoDropdown(event)">
            <span>Demo lead</span>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><polyline points="6 9 12 15 18 9"></polyline></svg>
          </button>
          <div class="dropdown-content">
            <div class="dropdown-menu-inner">
              <a onclick="closeDemoDropdown(); loadDemoLead('founder')">
                <strong>Startup Founder</strong><br>
                <small style="color:var(--text-muted)">Alex Rivera at KiteFlow AI</small>
              </a>
              <a onclick="closeDemoDropdown(); loadDemoLead('hr')">
                <strong>Head of HR</strong><br>
                <small style="color:var(--text-muted)">Maya Patel at Lumina Health</small>
              </a>
              <a onclick="closeDemoDropdown(); loadDemoLead('cto')">
                <strong>Chief Technology Officer</strong><br>
                <small style="color:var(--text-muted)">Marcus Sterling at Apex Payments</small>
              </a>
            </div>
          </div>
        </div>

        <button class="btn-primary" onclick="openAddLeadModal()">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
          <span>Add lead</span>
        </button>
      </div>
    </div>

    <div class="content-viewport">
      <!-- 0. CLAY HOME / FRONT PAGE TAB -->
      <div id="tab-home" class="tab-section active">
        <div class="clay-home-layout">
          
          <!-- Clay Hero Card (Emerald Deck) -->
          <div class="clay-hero-card">
            <!-- Emerald Green Hero Deck -->
            <div class="clay-hero-deck">
              <div class="clay-hero-left">
                <h1 class="clay-hero-headline">Autonomous Sales Engineering<br>to Scale Outbound Pipeline</h1>
              </div>
              <div class="clay-hero-right">
                <p class="clay-hero-subtext">
                  Research enterprise targets with live DuckDuckGo RAG, match custom product features to company announcements, and dispatch verified multi-touch sequences in 1 click.
                </p>
                <div class="clay-hero-actions">
                  <button class="btn-clay-white" onclick="switchTab('chat')">
                    <span>Start with Agent</span>
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
                  </button>
                  <button class="btn-clay-yellow" onclick="switchTab('discovery')">
                    <span>Company Recon</span>
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
                  </button>
                  <button class="btn-clay-pill-accent" onclick="triggerMarketMatch()" title="Find target companies that specifically need your product features">
                    <span>⚡ Find Matching Companies</span>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>
                  </button>
                  <button class="btn-clay-white" onclick="switchTab('analytics')" style="background:rgba(255,255,255,0.12); color:#ffffff; border-color:rgba(255,255,255,0.25);">
                    <span>📊 Email Analytics</span>
                  </button>
                </div>
                <div class="clay-hero-proof">
                  <span>or install directly with</span>
                  <span class="clay-pill-tech"><span class="clay-dot dot-green"></span> DuckDuckGo RAG</span>
                  <span class="clay-pill-tech"><span class="clay-dot dot-blue"></span> Local Ollama</span>
                  <span class="clay-pill-tech"><span class="clay-dot dot-amber"></span> Direct Gmail</span>
                </div>
              </div>
            </div>
          </div>

          <!-- Clay Interactive Feature Carousel -->
          <div class="clay-carousel-section">
            <div class="carousel-header-row">
              <div>
                <span class="carousel-slide-badge" style="background:var(--brand-lavender); color:var(--color-ink); margin-bottom:8px;">
                  INTERACTIVE FEATURE WALKTHROUGH
                </span>
                <h2 style="font-family:var(--font-display); font-size:32px; font-weight:500; letter-spacing:-1px; color:var(--text-primary); margin:0;">
                  How Autonomous Sales Engineering Works
                </h2>
                <p style="font-size:14.5px; color:var(--text-secondary); margin-top:4px;">
                  Explore every core capability designed to multiply executive reply rates and automate outbound GTM.
                </p>
              </div>

              <div class="carousel-nav-group">
                <button class="btn-carousel-pill" onclick="prevCarouselSlide()" title="Previous slide">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="15 18 9 12 15 6"></polyline></svg>
                  <span>Prev</span>
                </button>
                <button class="btn-carousel-pill" onclick="nextCarouselSlide()" title="Next slide">
                  <span>Next</span>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="9 18 15 12 9 6"></polyline></svg>
                </button>
              </div>
            </div>

            <!-- Carousel Viewport & Track -->
            <div class="clay-carousel-viewport" id="carousel-viewport" onmouseenter="pauseCarousel()" onmouseleave="resumeCarousel()">
              <div class="clay-carousel-track" id="carousel-track">
                
                <!-- Slide 1: Smart Feature-to-Company Demand Matching (User's Core Feature) -->
                <div class="clay-carousel-slide carousel-slide-lavender">
                  <div class="carousel-slide-left">
                    <span class="carousel-slide-badge" style="background:#ffffff; color:#7c3aed; border:1px solid #d8b4fe;">
                      ⭐ DYNAMIC FEATURE MATCHING
                    </span>
                    <h3 class="carousel-slide-title">Match the Right Feature to the Right Company</h3>
                    <p class="carousel-slide-desc">
                      OutreachIQ dynamically searches live target companies tailored directly to your saved product description and features — matching the exact capability solving each buyer's immediate operational need.
                    </p>
                    <div class="carousel-benefit-chips">
                      <span class="carousel-chip">🎯 Tailored to Your Entry</span>
                      <span class="carousel-chip">🌐 Live DuckDuckGo Recon</span>
                      <span class="carousel-chip">⚡ 1-Click Sequence Launch</span>
                    </div>
                    <div>
                      <button class="btn-clay-white" onclick="triggerMarketMatch()" style="box-shadow:0 4px 14px rgba(124,58,237,0.18);">
                        <span>⚡ Find Companies Needing My Product Now</span>
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
                      </button>
                    </div>
                  </div>
                  <div class="carousel-slide-right">
                    <div class="carousel-demo-card">
                      <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border-hairline); padding-bottom:8px;">
                        <strong style="font-size:13px; display:flex; align-items:center; gap:6px;">
                          <span style="width:8px; height:8px; border-radius:50%; background:#7c3aed; display:inline-block;"></span>
                          Feature-to-Company Intelligence
                        </strong>
                        <span style="font-family:var(--font-mono); font-size:11px; color:#7c3aed; font-weight:700;">LIVE MATRIX</span>
                      </div>
                      <div style="display:flex; flex-direction:column; gap:8px; font-size:12px;">
                        <div style="background:var(--color-surface-soft); padding:8px 12px; border-radius:8px; border-left:3px solid #ff4d8b;">
                          <strong>NVIDIA:</strong> Pitched <em>AI Hardware Benchmarking</em> (98% fit, Blackwell launch trigger)
                        </div>
                        <div style="background:var(--color-surface-soft); padding:8px 12px; border-radius:8px; border-left:3px solid #0d9488;">
                          <strong>Google:</strong> Pitched <em>1M-Token Context Search</em> (96% fit, Gemini 1.5 trigger)
                        </div>
                        <div style="background:var(--color-surface-soft); padding:8px 12px; border-radius:8px; border-left:3px solid #f59e0b;">
                          <strong>Apex Payments:</strong> Pitched <em>Zero-Setup Direct Dispatch</em> (94% fit, deliverability trigger)
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- Slide 2: DuckDuckGo Live RAG Reconnaissance -->
                <div class="clay-carousel-slide carousel-slide-mint">
                  <div class="carousel-slide-left">
                    <span class="carousel-slide-badge" style="background:#ffffff; color:#0d9488; border:1px solid #99f6e4;">
                      🔍 100% FACTUAL &amp; GROUNDED
                    </span>
                    <h3 class="carousel-slide-title">Zero-Hallucination Web Reconnaissance</h3>
                    <p class="carousel-slide-desc">
                      Before drafting a single word, our autonomous research agent scrapes real DuckDuckGo web results to verify official executive biographies, corporate press releases, and SEC/news filings. Zero fabricated claims.
                    </p>
                    <div class="carousel-benefit-chips">
                      <span class="carousel-chip">🔗 Clickable Source URLs</span>
                      <span class="carousel-chip">🛡️ Anti-Hallucination Policy</span>
                      <span class="carousel-chip">👥 Verified Decision-Makers</span>
                    </div>
                    <div>
                      <button class="btn-clay-white" onclick="switchTab('discovery')">
                        <span>Test Company Reconnaissance →</span>
                      </button>
                    </div>
                  </div>
                  <div class="carousel-slide-right">
                    <div class="carousel-demo-card">
                      <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border-hairline); padding-bottom:8px;">
                        <strong style="font-size:13px; color:var(--text-primary);">NVIDIA Corporation</strong>
                        <span class="badge" style="background:#22c55e; color:#ffffff; font-size:10px;">100% VERIFIED</span>
                      </div>
                      <div style="font-size:12px; color:var(--text-secondary); line-height:1.5;">
                        "NVIDIA unveiled the Blackwell computing platform to accelerate generative AI."
                      </div>
                      <div style="background:#f0fdf4; border:1px solid #bbf7d0; padding:8px 10px; border-radius:6px; font-size:11.5px; color:#15803d;">
                        ✓ Official Profile: <a href="https://www.nvidia.com" target="_blank" style="color:#15803d; font-weight:700; text-decoration:underline;">Jensen Huang (CEO &amp; Founder)</a>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- Slide 3: Adaptive Multi-Touch Cadence Sequencer -->
                <div class="clay-carousel-slide carousel-slide-peach">
                  <div class="carousel-slide-left">
                    <span class="carousel-slide-badge" style="background:#ffffff; color:#c2410c; border:1px solid #fed7aa;">
                      📅 HUMAN-IN-THE-LOOP CADENCE
                    </span>
                    <h3 class="carousel-slide-title">Multi-Touch Omnichannel Sequencer</h3>
                    <p class="carousel-slide-desc">
                      Never let a warm prospect go cold. Sequences adapt from an initial observation hook to deep role insights, concrete social proof, and a polite breakup — all held in Draft awaiting your human authorization.
                    </p>
                    <div class="carousel-benefit-chips">
                      <span class="carousel-chip">✉ Day 0: Observation Hook</span>
                      <span class="carousel-chip">💼 Day 3: LinkedIn Insight</span>
                      <span class="carousel-chip">📊 Day 7: Case Study Proof</span>
                      <span class="carousel-chip">🤝 Day 12: Polite Breakup</span>
                    </div>
                    <div>
                      <button class="btn-clay-white" onclick="switchTab('chat')">
                        <span>Draft Sequence with Agent →</span>
                      </button>
                    </div>
                  </div>
                  <div class="carousel-slide-right">
                    <div class="carousel-demo-card">
                      <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border-hairline); padding-bottom:8px;">
                        <strong style="font-size:13px;">Cadence Progression</strong>
                        <span style="font-family:var(--font-mono); font-size:10px; color:#c2410c; font-weight:700;">4 TOUCHPOINTS</span>
                      </div>
                      <div style="display:flex; flex-direction:column; gap:6px; font-size:11.5px;">
                        <div style="display:flex; justify-content:space-between; background:var(--color-surface-soft); padding:6px 10px; border-radius:6px;">
                          <span>Touch #1 [EMAIL]</span>
                          <span style="color:#22c55e; font-weight:600;">Drafted</span>
                        </div>
                        <div style="display:flex; justify-content:space-between; background:var(--color-surface-soft); padding:6px 10px; border-radius:6px;">
                          <span>Touch #2 [LINKEDIN]</span>
                          <span style="color:var(--text-muted);">Scheduled (Day 3)</span>
                        </div>
                        <div style="display:flex; justify-content:space-between; background:var(--color-surface-soft); padding:6px 10px; border-radius:6px;">
                          <span>Touch #3 [EMAIL]</span>
                          <span style="color:var(--text-muted);">Scheduled (Day 7)</span>
                        </div>
                        <div style="display:flex; justify-content:space-between; background:var(--color-surface-soft); padding:6px 10px; border-radius:6px;">
                          <span>Touch #4 [EMAIL]</span>
                          <span style="color:var(--text-muted);">Scheduled (Day 12)</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- Slide 4: 1-Click Native Email Dispatch -->
                <div class="clay-carousel-slide carousel-slide-pink">
                  <div class="carousel-slide-left">
                    <span class="carousel-slide-badge" style="background:#ffffff; color:#be185d; border:1px solid #fbcfe8;">
                      ⚡ ZERO SETUP REQUIRED
                    </span>
                    <h3 class="carousel-slide-title">Direct Native Gmail &amp; Mailto Dispatch</h3>
                    <p class="carousel-slide-desc">
                      Skip messy SMTP settings, DNS domain burn, and API credential nightmares. One click opens your authentic Gmail or local email client with verified recipient, subject, and grounded copy.
                    </p>
                    <div class="carousel-benefit-chips">
                      <span class="carousel-chip">⚡ 1-Click Gmail Web Compose</span>
                      <span class="carousel-chip">✉ System Mailto (Apple/Outlook)</span>
                      <span class="carousel-chip">🔒 Zero Password/API Risk</span>
                    </div>
                    <div>
                      <button class="btn-clay-white" onclick="switchTab('detail')">
                        <span>Inspect Active Email Dispatches →</span>
                      </button>
                    </div>
                  </div>
                  <div class="carousel-slide-right">
                    <div class="carousel-demo-card">
                      <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border-hairline); padding-bottom:8px;">
                        <strong style="font-size:13px;">1-Click Dispatch</strong>
                        <span style="color:#22c55e; font-size:11px; font-weight:700;">READY</span>
                      </div>
                      <div style="background:var(--color-surface-soft); padding:8px 10px; border-radius:6px; font-size:11.5px; color:var(--text-secondary); font-style:italic;">
                        "Hi Sundar, noticed Google's recent Gemini milestone. At OutreachIQ, we built..."
                      </div>
                      <div style="display:flex; gap:8px; margin-top:4px;">
                        <a href="mailto:sundar@google.com?subject=Gemini%20GTM%20Partnership" class="btn-primary" style="padding:6px 12px; font-size:11px; border-radius:9999px; height:auto; text-decoration:none;">✉ Open Mail Client</a>
                        <a href="https://mail.google.com/mail/?view=cm&fs=1&to=sundar@google.com&su=Gemini%20GTM%20Partnership" target="_blank" class="btn-secondary" style="padding:6px 12px; font-size:11px; border-radius:9999px; height:auto; text-decoration:none;">⚡ Gmail Compose</a>
                      </div>
                    </div>
                  </div>
                </div>

              </div>
            </div>

            <!-- Dots Indicator -->
            <div class="carousel-dots-row">
              <button class="carousel-dot active" onclick="goToCarouselSlide(0)" title="Slide 1: Feature-to-Company Matching"></button>
              <button class="carousel-dot" onclick="goToCarouselSlide(1)" title="Slide 2: RAG Reconnaissance"></button>
              <button class="carousel-dot" onclick="goToCarouselSlide(2)" title="Slide 3: Multi-Touch Sequencer"></button>
              <button class="carousel-dot" onclick="goToCarouselSlide(3)" title="Slide 4: Native Email Dispatch"></button>
            </div>
          </div>

          <!-- Market Demand Matcher Results Section (Initially hidden, revealed on trigger) -->
          <div id="market-matcher-results-section" style="display:none;" class="market-matcher-box">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; border-bottom:1px solid var(--border-hairline); padding-bottom:16px;">
              <div>
                <div style="display:flex; align-items:center; gap:8px;">
                  <span class="carousel-slide-badge" style="background:var(--brand-mint); color:var(--brand-teal);">
                    LIVE MARKET DEMAND MATCHING
                  </span>
                  <span id="market-matches-count-badge" class="carousel-slide-badge" style="background:var(--brand-lavender); color:var(--color-ink);">
                    20 TARGETS EVALUATED
                  </span>
                </div>
                <h3 style="font-family:var(--font-display); font-size:24px; font-weight:500; margin:6px 0 2px 0;">
                  Major Software Buyers That Need Your Specific Features
                </h3>
                <div style="font-size:13px; color:var(--text-muted);">
                  The agent evaluated market demand across top enterprise software buyers and mapped each to your highest-converting capability pillar.
                </div>
              </div>
              <button class="btn-secondary" onclick="closeMarketMatchResults()">
                <span>Close Results ✕</span>
              </button>
            </div>

            <!-- Category Filter Bar & Live Scanner -->
            <div style="margin-top:16px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
              <div style="display:flex; gap:6px; flex-wrap:wrap;">
                <button type="button" class="btn-category-filter active" data-cat="all" onclick="triggerMarketMatch('all')">All Major Buyers (20)</button>
                <button type="button" class="btn-category-filter" data-cat="Enterprise Cloud" onclick="triggerMarketMatch('Enterprise Cloud')">Cloud &amp; SaaS (11)</button>
                <button type="button" class="btn-category-filter" data-cat="AI & Data" onclick="triggerMarketMatch('AI & Data')">AI &amp; Data Infrastructure (7)</button>
                <button type="button" class="btn-category-filter" data-cat="Fintech" onclick="triggerMarketMatch('Fintech')">Fintech &amp; Dev Tools (1)</button>
              </div>

              <div style="display:flex; gap:8px; align-items:center;">
                <input type="text" id="market-matcher-custom-input" class="clay-input" placeholder="Scan custom target (e.g. Figma, Palantir)..." style="width:260px; height:34px; font-size:12px;" onkeypress="if(event.key==='Enter') scanCustomCompanyDemand()">
                <button type="button" class="btn-clay-pill-accent" onclick="scanCustomCompanyDemand()" style="height:34px; padding:0 14px; font-size:12px;">
                  <span>Scan Company ↗</span>
                </button>
              </div>
            </div>

            <div id="market-matcher-grid" class="matcher-card-grid"></div>
          </div>

          <!-- Saturated Clay Feature Cards Grid (2x2) -->
          <div class="clay-feature-grid">
            
            <!-- 1. Lavender Card: DuckDuckGo RAG Recon -->
            <div class="clay-card clay-card-lavender">
              <div>
                <div class="clay-card-header">
                  <span class="clay-card-tag">GROUNDED INTEL</span>
                  <span class="clay-card-badge">100% FACTUAL</span>
                </div>
                <h2 class="clay-card-title">DuckDuckGo RAG Reconnaissance</h2>
                <p class="clay-card-desc">
                  Scrapes verified corporate news, executive appointments, and public filings before writing a single word. Zero AI hallucinations.
                </p>
              </div>
              <div class="clay-card-preview" style="font-size:12.5px;">
                <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:8px;">
                  <strong style="display:flex; align-items:center; gap:6px;">
                    <span style="width:8px; height:8px; border-radius:50%; background:#22c55e; display:inline-block;"></span>
                    NVIDIA Corporation
                  </strong>
                  <span style="font-family:var(--font-mono); font-size:11px; color:var(--color-muted);">VERIFIED RESEARCH</span>
                </div>
                <div style="color:var(--color-body); line-height:1.45; margin-bottom:8px;">
                  "NVIDIA Blackwell architecture accelerates trillion-parameter AI models..."
                </div>
                <div style="display:flex; gap:12px; font-size:11px;">
                  <a href="https://www.nvidia.com" target="_blank" style="color:var(--color-ink); font-weight:600; text-decoration:underline;">Jensen Huang (Founder & CEO) ↗</a>
                </div>
              </div>
              <button class="clay-card-cta btn-card-dark" onclick="switchTab('discovery')">
                <span>Explore Company Recon</span>
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
              </button>
            </div>

            <!-- 2. Hot Pink Card: Outbound Sequences & 1-Click Direct Email -->
            <div class="clay-card clay-card-pink">
              <div>
                <div class="clay-card-header">
                  <span class="clay-card-tag">MULTI-TOUCH OUTBOUND</span>
                  <span class="clay-card-badge">HUMAN AUTHORIZED</span>
                </div>
                <h2 class="clay-card-title">1-Click Direct Email Dispatch</h2>
                <p class="clay-card-desc">
                  Personalized sequences drafted with grounded facts. Send straight to native Gmail compose or default mailto client with zero API keys.
                </p>
              </div>
              <div class="clay-card-preview" style="font-size:12px;">
                <div style="display:flex; justify-content:space-between; margin-bottom:6px;">
                  <span style="font-weight:600;">To: Sundar Pichai &lt;sundar@google.com&gt;</span>
                  <span style="font-family:var(--font-mono); color:#22c55e; font-weight:600;">Touch #1 Ready</span>
                </div>
                <div style="background:var(--color-surface-soft); color:var(--color-ink); padding:8px; border-radius:6px; margin-bottom:10px; font-style:italic;">
                  "Noticed Google's recent Gemini milestone. We built SalesPilot AI to automate pipeline..."
                </div>
                <div style="display:flex; gap:8px;">
                  <a href="mailto:sundar@google.com?subject=GTM%20Partnership" class="btn-primary" style="padding:6px 12px; font-size:11px; text-decoration:none;">✉ Open Mail Client</a>
                  <a href="https://mail.google.com/mail/?view=cm&fs=1&to=sundar@google.com&su=GTM%20Partnership" target="_blank" class="btn-secondary" style="padding:6px 12px; font-size:11px; text-decoration:none;">⚡ Gmail Compose</a>
                </div>
              </div>
              <button class="clay-card-cta btn-card-white" onclick="switchTab('detail')">
                <span>Inspect Active Sequences</span>
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
              </button>
            </div>

            <!-- 3. Deep Teal Card: Finite State Pipeline Control -->
            <div class="clay-card clay-card-teal">
              <div>
                <div class="clay-card-header">
                  <span class="clay-card-tag">PIPELINE CRM</span>
                  <span class="clay-card-badge">STATE MACHINE</span>
                </div>
                <h2 class="clay-card-title">Finite State Pipeline Control</h2>
                <p class="clay-card-desc">
                  Lead progression strictly governed: Discovered → Researched → Drafted → Approved → In Sequence → Converted.
                </p>
              </div>
              <div class="clay-card-preview">
                <div style="display:grid; grid-template-columns:repeat(3, 1fr); gap:12px; text-align:center;">
                  <div style="background:rgba(255,255,255,0.06); padding:10px; border-radius:8px;">
                    <div style="font-family:var(--font-display); font-size:24px; font-weight:700;" id="kpi-home-total">0</div>
                    <div style="font-size:11px; opacity:0.8;">Total Leads</div>
                  </div>
                  <div style="background:rgba(255,255,255,0.06); padding:10px; border-radius:8px;">
                    <div style="font-family:var(--font-display); font-size:24px; font-weight:700; color:#38bdf8;" id="kpi-home-sequence">0</div>
                    <div style="font-size:11px; opacity:0.8;">In Sequence</div>
                  </div>
                  <div style="background:rgba(255,255,255,0.06); padding:10px; border-radius:8px;">
                    <div style="font-family:var(--font-display); font-size:24px; font-weight:700; color:#22c55e;" id="kpi-home-won">0</div>
                    <div style="font-size:11px; opacity:0.8;">Escalated / Won</div>
                  </div>
                </div>
              </div>
              <button class="clay-card-cta btn-card-white" onclick="switchTab('leads')">
                <span>Open Lead Pipeline</span>
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
              </button>
            </div>

            <!-- 4. Warm Peach Card: Executive Decision-Maker Intelligence -->
            <div class="clay-card clay-card-peach">
              <div>
                <div class="clay-card-header">
                  <span class="clay-card-tag">EXECUTIVE RECON</span>
                  <span class="clay-card-badge">LIVE WEB AGENT</span>
                </div>
                <h2 class="clay-card-title">Decision-Maker Intelligence</h2>
                <p class="clay-card-desc">
                  Natural language commands: "Research NVIDIA" or "Research Google" automatically discovers executive leadership and drafts outreach.
                </p>
              </div>
              <div class="clay-card-preview" style="font-size:12px;">
                <div style="font-weight:600; margin-bottom:6px;">Try Instant Commands:</div>
                <div style="display:flex; flex-wrap:wrap; gap:6px;">
                  <button class="quick-chip" onclick="switchTab('chat'); sendQuickCommand('Research NVIDIA')">Research NVIDIA</button>
                  <button class="quick-chip" onclick="switchTab('chat'); sendQuickCommand('Research Google')">Research Google</button>
                  <button class="quick-chip" onclick="switchTab('chat'); sendQuickCommand('Research Satya Nadella at Microsoft, CEO')">Research Satya Nadella</button>
                </div>
              </div>
              <button class="clay-card-cta btn-card-dark" onclick="switchTab('chat')">
                <span>Open Chat Console</span>
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
              </button>
            </div>

          </div>

        </div>
      </div>

      <!-- 1. CHAT TAB -->
      <div id="tab-chat" class="tab-section">
        <div class="chat-layout">
          <div class="chat-container">
            <div class="chat-hero-banner">
              <div class="chat-hero-top">
                <div class="chat-hero-title">
                  <span>Chat and command console</span>
                  <span class="badge badge-LIVE">Verified research</span>
                </div>
                <div style="font-size:11px; color:var(--text-muted); font-family:var(--font-mono);">
                  Anti-hallucination policy active
                </div>
              </div>
              <div class="chat-hero-subtitle">
                Factual research with DuckDuckGo RAG. All sequence touches are held in Draft awaiting approval.
              </div>
              <div class="quick-chips-row">
                <span style="font-size:11px; color:var(--text-muted);">Quick commands:</span>
                <button class="quick-chip" onclick="sendQuickCommand('Research NVIDIA')">Research NVIDIA</button>
                <button class="quick-chip" onclick="sendQuickCommand('Research Google')">Research Google</button>
                <button class="quick-chip" onclick="sendQuickCommand('Research Microsoft')">Research Microsoft</button>
                <button class="quick-chip" onclick="sendQuickCommand('Research Satya Nadella at Microsoft, CEO')">Research Satya Nadella at Microsoft, CEO</button>
                <button class="quick-chip" onclick="loadDemoLead('founder')">Use demo lead</button>
              </div>
            </div>

            <!-- Messages Stream -->
            <div class="chat-messages" id="chat-messages">
              <div class="message-wrapper agent-wrap">
                <div class="msg-avatar">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
                </div>
                <div class="message-bubble message agent">
                  <div class="message-header-meta">
                    <span class="message-sender-name">Outreach Agent</span>
                    <span class="message-grounding-tag">DuckDuckGo RAG</span>
                    <span style="margin-left:auto;">Ready</span>
                  </div>
                  Personalized sales outreach agent with local RAG grounding.<br><br>
                  <strong>Supported commands:</strong><br>
                  • <strong>Company discovery:</strong> Enter <code>Research NVIDIA</code> or <code>Research Google</code> to find company details and verified public leadership.<br>
                  • <strong>Named lead research:</strong> Enter <code>Research Satya Nadella at Microsoft, CEO</code> to research context and draft Touch #1.<br>
                  • <strong>Human authorization:</strong> Touches remain in <em>Draft - Awaiting Approval</em> until approved.
                </div>
              </div>
            </div>

            <!-- Input Dock -->
            <div class="chat-input-bar">
              <div class="input-wrapper">
                <input type="text" id="chat-input" class="chat-input" placeholder="Enter company or lead (e.g. 'Research NVIDIA' or 'Research Satya Nadella at Microsoft, CEO')..." onkeypress="if(event.key==='Enter') sendChatMessage()">
                <span class="input-kbd-hint">Return ↵</span>
              </div>
              <button class="btn-primary" onclick="sendChatMessage()">
                <span>Send</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- 2. COMPANY DISCOVERY TAB -->
      <div id="tab-discovery" class="tab-section">
        <div class="discovery-container">
          <div style="margin-bottom:16px;">
            <h2 style="font-size:18px; font-weight:600; color:var(--text-primary);">Company discovery</h2>
            <p style="font-size:12.5px; color:var(--text-muted); margin-top:2px;">
              Enter a company name. The agent retrieves company overview, announcements, and up to 3 verified decision-makers via DuckDuckGo search.
            </p>
          </div>

          <div class="search-console-card">
            <div class="search-input-row">
              <input type="text" id="discovery-company-input" placeholder="Company name (e.g. NVIDIA, Google, Microsoft, Infosys)..." onkeypress="if(event.key==='Enter') runCompanyDiscovery()">
              <button class="btn-primary" onclick="runCompanyDiscovery()">
                <span>Discover prospects</span>
              </button>
              <button class="btn-clay-yellow" onclick="triggerMarketMatch()" title="Find companies needing your specific product features" style="white-space:nowrap;">
                <span>⚡ Auto-Match for My Product</span>
              </button>
            </div>
            <div class="search-presets-row">
              <div class="preset-links-group">
                <span>Presets:</span>
                <span class="preset-pill" onclick="setDiscoveryInput('NVIDIA')">NVIDIA</span>
                <span class="preset-pill" onclick="setDiscoveryInput('Google')">Google</span>
                <span class="preset-pill" onclick="setDiscoveryInput('Microsoft')">Microsoft</span>
                <span class="preset-pill" onclick="setDiscoveryInput('Infosys')">Infosys</span>
              </div>
              <label class="toggle-control" title="When checked, searches only offline verified datasets instead of live DuckDuckGo">
                <input type="checkbox" id="discovery-demo-mode">
                <span>⚡ Local Fast Mode</span>
              </label>
            </div>
          </div>

          <!-- Progress indicator -->
          <div id="discovery-progress" style="display:none; margin-bottom:16px;">
            <div class="panel-box">
              <div style="display:flex; align-items:center; gap:8px;">
                <div class="thinking-spinner"></div>
                <strong style="color:var(--text-primary); font-size:13px;" id="discovery-stage-text">Agent Researching Company Intelligence...</strong>
              </div>
              <div style="font-size:11.5px; color:var(--text-muted); margin-top:4px;" id="discovery-substage-text">
                1. Web Intelligence Retrieval ➔ 2. RAG Ranking ➔ 3. Executive Role Verification Gate
              </div>
            </div>
          </div>

          <!-- Discovery Results Container -->
          <div id="discovery-results" style="display:none;"></div>
        </div>
      </div>

      <!-- 3. LEADS & PIPELINE TAB -->
      <div id="tab-leads" class="tab-section">
        <div class="pipeline-container">
          <div class="kpi-stats-grid">
            <div class="kpi-card">
              <div class="kpi-label"><span>Total leads</span></div>
              <div class="kpi-value" id="kpi-total-leads">0</div>
              <div class="kpi-subtext">Active records in database</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-label"><span>Awaiting approval</span></div>
              <div class="kpi-value" id="kpi-awaiting-approval" style="color:var(--semantic-warning);">0</div>
              <div class="kpi-subtext">Requires human authorization</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-label"><span>In sequence</span></div>
              <div class="kpi-value" id="kpi-in-sequence">0</div>
              <div class="kpi-subtext">Active cadence steps</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-label"><span>Escalated to human</span></div>
              <div class="kpi-value" id="kpi-escalated">0</div>
              <div class="kpi-subtext">Replies requiring manual attention</div>
            </div>
          </div>

          <div class="pipeline-filter-bar">
            <div>
              <h2 style="font-size:16px; font-weight:600; color:var(--text-primary);">Lead pipeline</h2>
              <div style="font-size:12px; color:var(--text-muted); margin-top:2px;">Persistent state machine in SQLite</div>
            </div>
            <input type="text" id="lead-search-filter" class="search-filter-input" placeholder="Search by name, company, or role..." oninput="filterLeadCards()">
          </div>

          <div class="lead-grid" id="lead-grid"></div>
        </div>
      </div>

      <!-- 4. RAG DOSSIER & SEQUENCE TAB -->
      <div id="tab-detail" class="tab-section">
        <div id="detail-empty" style="text-align:center; padding:60px 20px; color:var(--text-muted); max-width:540px; margin:0 auto;">
          <h3 style="font-size:15px; color:var(--text-primary); font-weight:500; margin-bottom:6px;">No lead selected</h3>
          <p style="font-size:12.5px; line-height:1.5;">Select a lead from the <strong>Leads and pipeline</strong> tab or run <strong>Company discovery</strong> to view dossier and touches.</p>
        </div>

        <div id="detail-content" style="display:none; max-width:1080px; margin:0 auto;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:18px; flex-wrap:wrap; gap:12px; background:var(--surface-card); border:1px solid var(--border-hairline); padding:16px 20px; border-radius:var(--radius-lg);">
            <div>
              <h2 id="lead-detail-name" style="font-size:18px; font-weight:600; color:var(--text-primary);">-</h2>
              <div id="lead-detail-subtitle" style="color:var(--text-muted); font-size:13px; margin-top:2px;">-</div>
            </div>
            <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;" id="lead-detail-header-actions">
              <a id="header-direct-email-btn" href="#" class="btn-primary" style="display:none; text-decoration:none; height:32px; align-items:center; gap:6px;">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
                <span id="header-direct-email-text">Direct email</span>
              </a>
              <button class="btn-secondary" onclick="openSimulateReplyModal()">
                <span>Simulate inbound reply</span>
              </button>
              <button class="btn-secondary" onclick="openSimulateAdvanceModal()">
                <span>Advance cadence (no reply)</span>
              </button>
            </div>
          </div>

          <div class="dossier-layout-grid">
            <!-- Left Column: Dossier -->
            <div>
              <div class="panel-box">
                <div class="panel-title">
                  <span>DuckDuckGo RAG research dossier</span>
                  <span class="badge badge-LIVE">Verified</span>
                </div>
                <div id="dossier-warning-area"></div>
                <div id="dossier-body" style="font-size:13px; line-height:1.6;">-</div>
              </div>
            </div>

            <!-- Right Column: Touches and Replies -->
            <div>
              <div class="panel-box">
                <div class="panel-title">
                  <span>Multi-touch sequence</span>
                  <span style="font-size:11px; color:var(--text-muted);">Human approval required</span>
                </div>
                <div id="touches-body">-</div>
              </div>

              <div class="panel-box">
                <div class="panel-title">
                  <span>Inbound replies and intent classification</span>
                </div>
                <div id="replies-body">-</div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 4B. OUTBOUND & EMAIL ANALYTICS TAB -->
      <div id="tab-analytics" class="tab-section">
        <div style="max-width:1160px; margin:0 auto; display:flex; flex-direction:column; gap:24px;">
          
          <!-- Top Header Row -->
          <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:16px;">
            <div>
              <div style="display:inline-flex; align-items:center; gap:6px; background:var(--brand-mint); color:#064e3b; font-size:11px; font-weight:700; padding:3px 10px; border-radius:var(--radius-pill); margin-bottom:8px;">
                <span style="width:7px; height:7px; border-radius:50%; background:#10b981;"></span>
                REAL-TIME TELEMETRY &amp; ATTRIBUTION
              </div>
              <h2 style="font-family:var(--font-display); font-size:26px; font-weight:500; color:var(--text-primary); margin:0;">
                Outbound Performance &amp; Email Analytics
              </h2>
              <p style="font-size:13px; color:var(--text-secondary); margin-top:4px;">
                Comprehensive metrics across live DuckDuckGo RAG research, feature-fit relevancy, open rates, and executive replies.
              </p>
            </div>
            <div style="display:flex; align-items:center; gap:10px;">
              <button class="btn-secondary" onclick="loadAnalytics()">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"></polyline><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path></svg>
                <span>Refresh Analytics</span>
              </button>
              <button class="btn-clay-yellow" onclick="switchTab('chat')" style="padding:9px 18px; font-size:13px;">
                <span>Launch New Campaign</span>
              </button>
            </div>
          </div>

          <!-- 4 KPI Stat Cards -->
          <div class="kpi-grid">
            <div class="kpi-card">
              <div class="kpi-top">
                <span class="kpi-label">Total Leads Researched</span>
                <span class="kpi-badge badge-green">Live SQLite</span>
              </div>
              <div class="kpi-value" id="analytics-total-leads">0</div>
              <div class="kpi-sub" id="analytics-sub-leads">Active records in pipeline</div>
            </div>

            <div class="kpi-card">
              <div class="kpi-top">
                <span class="kpi-label">Touches Approved &amp; Sent</span>
                <span class="kpi-badge badge-green">Human Gated</span>
              </div>
              <div class="kpi-value" id="analytics-touches-sent">0</div>
              <div class="kpi-sub" id="analytics-sub-touches">0 awaiting approval</div>
            </div>

            <div class="kpi-card">
              <div class="kpi-top">
                <span class="kpi-label">Inbound Reply Rate</span>
                <span class="kpi-badge badge-lavender">Intent Classified</span>
              </div>
              <div class="kpi-value" id="analytics-reply-rate">0.0%</div>
              <div class="kpi-sub" id="analytics-sub-replies">0 inbound replies recorded</div>
            </div>

            <div class="kpi-card">
              <div class="kpi-top">
                <span class="kpi-label">Escalated to Human</span>
                <span class="kpi-badge badge-amber">High Intent</span>
              </div>
              <div class="kpi-value" id="analytics-escalated-count">0</div>
              <div class="kpi-sub" id="analytics-sub-conversion">0.0% lead escalation rate</div>
            </div>
          </div>

          <!-- Two Main Visualization Panels -->
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:20px;">
            <!-- Conversion Funnel Panel -->
            <div class="panel-box" style="margin:0;">
              <div class="panel-title" style="display:flex; justify-content:space-between; align-items:center;">
                <span>Live Pipeline Conversion Funnel</span>
                <span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);" id="analytics-funnel-badge">0 LEADS</span>
              </div>
              <div id="analytics-funnel-body" style="padding:16px 0 6px 0; display:flex; flex-direction:column; gap:14px;">
                <div style="color:var(--text-muted); font-size:13px;">Loading funnel metrics...</div>
              </div>
            </div>

            <!-- Stage Distribution & Capabilities Panel -->
            <div class="panel-box" style="margin:0;">
              <div class="panel-title" style="display:flex; justify-content:space-between; align-items:center;">
                <span>Active Capability Pillars &amp; Status Breakdown</span>
                <span class="badge-mint" style="font-size:10px; font-weight:700;">LIVE STATUS</span>
              </div>
              <div id="analytics-breakdown-body" style="padding:14px 0 6px 0; display:flex; flex-direction:column; gap:12px;">
                <div style="color:var(--text-muted); font-size:13px;">Loading breakdown...</div>
              </div>
            </div>
          </div>

          <!-- Dispatched Sequence Audit Stream -->
          <div class="panel-box" style="margin:0;">
            <div class="panel-title" style="display:flex; justify-content:space-between; align-items:center;">
              <span>Live Lead &amp; Sequence Telemetry Stream</span>
              <span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">SQLITE SYNC</span>
            </div>
            <div class="table-container" style="margin-top:12px;">
              <table>
                <thead>
                  <tr>
                    <th>Executive Lead</th>
                    <th>Company</th>
                    <th>Matched Capability</th>
                    <th>Cadence</th>
                    <th>Touch Status</th>
                    <th>Reply / Lead Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody id="analytics-stream-body">
                  <!-- Rendered via JS -->
                </tbody>
              </table>
            </div>
          </div>

        </div>
      </div>

      <!-- 5. SETTINGS TAB -->
      <div id="tab-settings" class="tab-section">
        <div style="max-width:720px; margin:0 auto;">
          <div style="margin-bottom:18px;">
            <h2 style="font-size:18px; font-weight:600; color:var(--text-primary);">Product and sender settings</h2>
            <p style="color:var(--text-muted); font-size:12.5px; margin-top:2px;">
              Configure product details. The agent uses only these values in every outreach email without invented numbers or capabilities.
            </p>
          </div>

          <div class="panel-box">
            <div class="form-group">
              <label>Product name</label>
              <input type="text" id="setting-product-name" placeholder="e.g. LeadPulse AI" oninput="updateSettingsPreview()">
            </div>
            <div class="form-group">
              <label>What my product does</label>
              <textarea id="setting-what-it-does" rows="3" placeholder="e.g. Automates personalized multi-touch outreach for B2B tech sales teams with factual research grounding." oninput="updateSettingsPreview()"></textarea>
            </div>
            <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
              <div class="form-group">
                <label>Sender name</label>
                <input type="text" id="setting-sender-name" placeholder="e.g. Rahul Sharma" oninput="updateSettingsPreview()">
              </div>
              <div class="form-group">
                <label>Company name</label>
                <input type="text" id="setting-company-name" placeholder="e.g. ApexScale Labs" oninput="updateSettingsPreview()">
              </div>
            </div>
            <div class="form-group">
              <label>Calendar link (optional)</label>
              <input type="text" id="setting-calendly" placeholder="e.g. https://cal.com/rahul/15min" oninput="updateSettingsPreview()">
            </div>

            <!-- Product Features & Capability Pillars Builder -->
            <div style="margin:24px 0 16px 0; border-top:1px solid var(--border-hairline); padding-top:20px;">
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
                <div>
                  <h3 style="font-size:15px; font-weight:600; color:var(--text-primary); display:flex; align-items:center; gap:8px;">
                    <span>Product Features &amp; Capability Pillars</span>
                    <span class="badge" style="background:var(--brand-lavender); color:var(--color-ink); font-size:10px;">FEATURE FIT MATCHER</span>
                  </h3>
                  <div style="font-size:12px; color:var(--text-muted); margin-top:2px;">
                    Define distinct product features. The agent will match each prospective company's needs to the right feature to maximize response rates.
                  </div>
                </div>
                <button type="button" class="btn-secondary" onclick="addFeatureRow()" style="padding:6px 14px; font-size:12px;">
                  <span>+ Add Feature</span>
                </button>
              </div>

              <!-- Container for feature cards -->
              <div id="features-builder-container"></div>
            </div>

            <!-- AI Engine & API Keys Configuration (NVIDIA NIM / Google Gemini / Local Ollama) -->
            <div style="margin:24px 0 16px 0; border-top:1px solid var(--border-hairline); padding-top:20px;">
              <h3 style="font-size:15px; font-weight:600; color:var(--text-primary); display:flex; align-items:center; gap:8px; margin-bottom:4px;">
                <span>AI Engine &amp; API Key Settings (Optional — Cloud Acceleration)</span>
                <span class="badge" style="background:#dcfce7; color:#15803d; font-size:10px;">NVIDIA NIM / GEMINI / OLLAMA</span>
              </h3>
              <p style="font-size:12px; color:var(--text-muted); margin-bottom:12px;">
                Provide an NVIDIA NIM key (nvapi-...) or Google Gemini key (AIza...) for fast (~1s) responses, or leave blank to use local Ollama.
              </p>
              <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
                <div class="form-group">
                  <label>NVIDIA NIM API Key (nvapi-...)</label>
                  <input type="password" id="setting-nvidia-key" placeholder="nvapi-... (Recommended for Llama-3.3-70B)">
                </div>
                <div class="form-group">
                  <label>Google Gemini API Key (AIza...)</label>
                  <input type="password" id="setting-gemini-key" placeholder="AIza... (Best for strict JSON parsing)">
                </div>
              </div>
            </div>

            <div style="margin:16px 0; background:var(--surface-deep); border:1px solid var(--border-hairline); border-radius:var(--radius-md); padding:12px 14px;">
              <div style="font-size:11px; font-family:var(--font-mono); color:var(--text-muted); margin-bottom:6px;">Signature preview</div>
              <div id="settings-signature-preview" style="font-size:12.5px; color:var(--text-secondary); line-height:1.5;">-</div>
            </div>

            <div style="display:flex; justify-content:space-between; align-items:center; margin-top:20px;">
              <button class="btn-primary" onclick="saveSettings()">Save settings</button>
              <span id="settings-save-status" style="font-size:12.5px; color:var(--semantic-positive); display:none;">Settings saved</span>
            </div>

            <div style="margin-top:20px; padding:16px 20px; background:linear-gradient(135deg, #f5f0ff 0%, #ece5fc 100%); border-radius:var(--radius-lg); border:1px solid #d8b4fe; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
              <div>
                <strong style="color:#1e1b4b; font-size:14px;">⚡ Ready to Find Prospects for These Features?</strong>
                <div style="font-size:12px; color:#4338ca; margin-top:2px;">The agent saves your product entry and dynamically searches live companies matching your exact description.</div>
              </div>
              <button class="btn-clay-yellow" onclick="saveSettingsAndFindMatches()">
                <span>Find Matching Companies Now →</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- 6. LOGS TAB -->
      <div id="tab-logs" class="tab-section">
        <div style="max-width:1080px; margin:0 auto;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; flex-wrap:wrap; gap:8px;">
            <div>
              <h2 style="font-size:18px; font-weight:600; color:var(--text-primary);">Decision logs</h2>
              <div style="font-size:12px; color:var(--text-muted); margin-top:2px;">Reasoning audit trail for autonomous state transitions</div>
            </div>
            <button class="btn-secondary" onclick="loadLogs()">
              <span>Refresh</span>
            </button>
          </div>

          <div class="table-container">
            <table>
              <thead>
                <tr>
                  <th style="width:160px;">Timestamp</th>
                  <th style="width:80px;">Lead ID</th>
                  <th style="width:140px;">Stage</th>
                  <th style="width:180px;">Decision</th>
                  <th>Reasoning log</th>
                </tr>
              </thead>
              <tbody id="logs-table-body"></tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- Modal: Spotlight Command Palette (Cmd+K) -->
  <div class="modal-backdrop" id="spotlight-modal" onclick="if(event.target===this) closeSpotlightModal()">
    <div class="modal spotlight-modal">
      <div class="spotlight-search-bar">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
        <input type="text" id="spotlight-input" class="spotlight-input" placeholder="Type a command or tab name..." oninput="filterSpotlightList(this.value)" onkeydown="handleSpotlightKey(event)">
        <span style="font-size:11px; color:var(--text-muted); font-family:var(--font-mono);">Esc</span>
      </div>
      <div class="spotlight-list" id="spotlight-list"></div>
    </div>
  </div>

  <!-- Modal: Add Lead -->
  <div class="modal-backdrop" id="add-lead-modal" onclick="if(event.target===this) closeAddLeadModal()">
    <div class="modal">
      <h2 style="font-size:16px; font-weight:600; margin-bottom:14px;">Add new lead</h2>
      <div class="form-group">
        <label>Full name</label>
        <input type="text" id="lead-name" placeholder="e.g. Satya Nadella">
      </div>
      <div class="form-group">
        <label>Company</label>
        <input type="text" id="lead-company" placeholder="e.g. Microsoft">
      </div>
      <div class="form-group">
        <label>Role</label>
        <input type="text" id="lead-role" placeholder="e.g. CEO">
      </div>
      <div class="form-group">
        <label>Industry</label>
        <input type="text" id="lead-industry" placeholder="e.g. Enterprise Software">
      </div>
      <div class="modal-actions">
        <button class="btn-secondary" onclick="closeAddLeadModal()">Cancel</button>
        <button class="btn-primary" onclick="submitNewLead()">Launch research and draft</button>
      </div>
    </div>
  </div>

  <!-- Modal: Simulate Inbound Reply -->
  <div class="modal-backdrop" id="simulate-reply-modal" onclick="if(event.target===this) closeSimulateReplyModal()">
    <div class="modal">
      <h2 style="font-size:16px; font-weight:600; margin-bottom:10px;">Simulate inbound reply</h2>
      <p style="font-size:12.5px; color:var(--text-muted); margin-bottom:14px;">
        Select an inbound reply preset or enter custom response text to test intent classification.
      </p>

      <div style="display:flex; flex-direction:column; gap:6px; margin-bottom:14px;">
        <button class="btn-secondary" style="justify-content:flex-start; text-align:left;" onclick="applySimulatePreset('Sounds good, let\'s schedule a brief 15-minute call on Tuesday.')">
          <span style="color:var(--semantic-positive);">Interested:</span> "Sounds good, let's schedule a call on Tuesday."
        </button>
        <button class="btn-secondary" style="justify-content:flex-start; text-align:left;" onclick="applySimulatePreset('We already use a competitor and are locked into an annual agreement.')">
          <span style="color:var(--semantic-warning);">Objection:</span> "We already use a competitor, not right now."
        </button>
        <button class="btn-secondary" style="justify-content:flex-start; text-align:left;" onclick="applySimulatePreset('I am currently out of the office on annual leave until next Monday.')">
          <span style="color:var(--accent);">Out of office:</span> "I am out of office until next Monday."
        </button>
        <button class="btn-secondary" style="justify-content:flex-start; text-align:left;" onclick="applySimulatePreset('Please remove me from your outreach list and unsubscribe.')">
          <span style="color:var(--semantic-negative);">Not interested:</span> "Please unsubscribe me from this list."
        </button>
      </div>

      <div class="form-group">
        <label>Custom reply text</label>
        <textarea id="simulate-custom-reply" rows="3" placeholder="Enter simulated prospect reply message..."></textarea>
      </div>

      <div class="modal-actions">
        <button class="btn-secondary" onclick="closeSimulateReplyModal()">Cancel</button>
        <button class="btn-primary" onclick="submitSimulateReply()">Classify reply</button>
      </div>
    </div>
  </div>

  <!-- Modal: Advance Cadence -->
  <div class="modal-backdrop" id="simulate-advance-modal" onclick="if(event.target===this) closeSimulateAdvanceModal()">
    <div class="modal">
      <h2 style="font-size:16px; font-weight:600; margin-bottom:10px;">Advance cadence (no reply)</h2>
      <p style="font-size:12.5px; color:var(--text-muted); line-height:1.5; margin-bottom:16px;">
        Simulate cadence timeout expiration. The agent will draft the next scheduled touch, held in Draft awaiting approval.
      </p>
      <div class="modal-actions">
        <button class="btn-secondary" onclick="closeSimulateAdvanceModal()">Cancel</button>
        <button class="btn-primary" onclick="confirmCadenceAdvance()">Advance cadence</button>
      </div>
    </div>
  </div>

  <script>
    let activeLeadId = null;
    let latestDiscoveryData = null;
    let allLoadedLeads = [];
    let currentTouchesById = {};
    let chatDiscoveryByCompany = {};

    function copyToClipboard(text) {
      if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
      }
      fallbackCopy(text);
      return Promise.resolve();
    }

    function fallbackCopy(text) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); } catch (e) {}
      document.body.removeChild(ta);
    }

    function toggleDemoDropdown(e) {
      if (e) e.stopPropagation();
      const dd = document.getElementById('demo-dropdown');
      if (dd) dd.classList.toggle('open');
    }

    function closeDemoDropdown() {
      const dd = document.getElementById('demo-dropdown');
      if (dd) dd.classList.remove('open');
    }

    document.addEventListener('click', (e) => {
      const dd = document.getElementById('demo-dropdown');
      if (dd && !dd.contains(e.target)) dd.classList.remove('open');
    });

    // Subtle Web Audio Feedback
    const SoundFX = {
      enabled: localStorage.getItem('agent_sound') !== 'false',
      ctx: null,
      init() {
        if (!this.ctx && (window.AudioContext || window.webkitAudioContext)) {
          this.ctx = new (window.AudioContext || window.webkitAudioContext)();
        }
        if (this.ctx && this.ctx.state === 'suspended') {
          this.ctx.resume().catch(() => {});
        }
      },
      toggle() {
        this.enabled = !this.enabled;
        localStorage.setItem('agent_sound', this.enabled ? 'true' : 'false');
        this.updateUI();
        if (this.enabled) this.playTone(600, 0.04);
        showToast(this.enabled ? 'Audio feedback on' : 'Audio feedback off');
      },
      updateUI() {
        const btn = document.getElementById('sound-toggle-btn');
        if (btn) {
          btn.innerHTML = this.enabled ? '<span>Audio on</span>' : '<span style="color:var(--text-muted);">Audio off</span>';
        }
      },
      playTone(freq, duration = 0.05, type = 'sine') {
        if (!this.enabled) return;
        try {
          this.init();
          if (!this.ctx) return;
          const osc = this.ctx.createOscillator();
          const gain = this.ctx.createGain();
          osc.type = type;
          osc.frequency.setValueAtTime(freq, this.ctx.currentTime);
          gain.gain.setValueAtTime(0.04, this.ctx.currentTime);
          gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + duration);
          osc.connect(gain);
          gain.connect(this.ctx.destination);
          osc.start();
          osc.stop(this.ctx.currentTime + duration);
        } catch(e) {}
      },
      playClick() { this.playTone(700, 0.03, 'sine'); },
      playSend() { this.playTone(420, 0.06, 'triangle'); },
      playReceive() { this.playTone(640, 0.06, 'sine'); },
      playSuccess() { this.playTone(550, 0.08, 'sine'); }
    };

    function showToast(message) {
      const container = document.getElementById('toast-container');
      const toast = document.createElement('div');
      toast.className = 'toast';
      toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
      container.appendChild(toast);
      setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transition = 'opacity 140ms ease';
        setTimeout(() => toast.remove(), 160);
      }, 2800);
    }

    function escapeHtml(str) {
      if (str === null || str === undefined) return '';
      return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // =========================================================================
    // Interactive Clay Carousel Controllers
    // =========================================================================
    let currentCarouselSlide = 0;
    const totalCarouselSlides = 4;
    let carouselTimer = null;

    function updateCarousel() {
      const track = document.getElementById('carousel-track');
      if (track) {
        track.style.transform = `translateX(-${currentCarouselSlide * 100}%)`;
      }
      const dots = document.querySelectorAll('.carousel-dot');
      dots.forEach((dot, idx) => {
        if (idx === currentCarouselSlide) {
          dot.classList.add('active');
        } else {
          dot.classList.remove('active');
        }
      });
    }

    function nextCarouselSlide() {
      currentCarouselSlide = (currentCarouselSlide + 1) % totalCarouselSlides;
      updateCarousel();
    }

    function prevCarouselSlide() {
      currentCarouselSlide = (currentCarouselSlide - 1 + totalCarouselSlides) % totalCarouselSlides;
      updateCarousel();
    }

    function goToCarouselSlide(index) {
      SoundFX.playClick();
      currentCarouselSlide = index;
      updateCarousel();
    }

    function pauseCarousel() {
      if (carouselTimer) {
        clearInterval(carouselTimer);
        carouselTimer = null;
      }
    }

    function resumeCarousel() {
      pauseCarousel();
      carouselTimer = setInterval(nextCarouselSlide, 6000);
    }

    // =========================================================================
    // Product Capability Features Manager (Tab Settings)
    // =========================================================================
    let productFeaturesList = [];

    function renderFeaturesBuilder() {
      const container = document.getElementById('features-builder-container');
      if (!container) return;

      if (!productFeaturesList || productFeaturesList.length === 0) {
        container.innerHTML = `
          <div style="padding:24px; text-align:center; background:#ffffff; border:1px dashed var(--border-hairline); border-radius:var(--radius-lg); color:var(--text-muted); font-size:13px;">
            No capability features configured yet. Click <strong>"+ Add Feature"</strong> above to define product pillars.
          </div>
        `;
        return;
      }

      container.innerHTML = productFeaturesList.map((feat, idx) => `
        <div class="feature-manager-item" data-index="${idx}">
          <div class="feature-manager-header">
            <div style="display:flex; align-items:center; gap:8px;">
              <span class="feature-index-badge">#${idx + 1}</span>
              <strong id="feat-title-label-${idx}" style="font-size:14px; color:var(--color-ink);">${escapeHtml(feat.name || 'Untitled Feature')}</strong>
            </div>
            <div style="display:flex; align-items:center; gap:8px;">
              <span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${escapeHtml(feat.id || 'feat_' + (idx + 1))}</span>
              <button type="button" class="btn-remove-feature" onclick="removeFeatureRow(${idx})" title="Remove this capability pillar">✕</button>
            </div>
          </div>
          <div class="feature-manager-grid">
            <div>
              <label class="clay-field-label">Feature / Capability Name</label>
              <input type="text" class="clay-input" value="${escapeHtml(feat.name || '')}" oninput="updateFeatureData(${idx}, 'name', this.value)" placeholder="e.g. Real-Time Lead RAG Recon">
            </div>
            <div>
              <label class="clay-field-label">Core Benefit Headline</label>
              <input type="text" class="clay-input" value="${escapeHtml(feat.headline || '')}" oninput="updateFeatureData(${idx}, 'headline', this.value)" placeholder="e.g. Scrapes DuckDuckGo live web intelligence">
            </div>
          </div>
          <div style="margin-top:10px;">
            <label class="clay-field-label">Description of Functionality</label>
            <textarea class="clay-textarea" rows="2" oninput="updateFeatureData(${idx}, 'description', this.value)" placeholder="Explain how this feature works...">${escapeHtml(feat.description || '')}</textarea>
          </div>
          <div class="feature-manager-grid" style="margin-top:10px;">
            <div>
              <label class="clay-field-label">Target Trigger (Which Companies Need This?)</label>
              <input type="text" class="clay-input" value="${escapeHtml(feat.target_trigger || '')}" oninput="updateFeatureData(${idx}, 'target_trigger', this.value)" placeholder="e.g. Companies scaling AI infrastructure, launching hardware...">
            </div>
            <div>
              <label class="clay-field-label">Pitch Angle & Hook (High Reply Rate Strategy)</label>
              <input type="text" class="clay-input" value="${escapeHtml(feat.pitch_angle || '')}" oninput="updateFeatureData(${idx}, 'pitch_angle', this.value)" placeholder="e.g. Cite verified executive news with 100% accuracy...">
            </div>
          </div>
        </div>
      `).join('');
    }

    function addFeatureRow() {
      SoundFX.playClick();
      const newIndex = productFeaturesList.length + 1;
      productFeaturesList.push({
        id: 'feat_custom_' + Date.now().toString(36),
        name: 'New Product Capability #' + newIndex,
        headline: 'High-Value Enterprise Advantage',
        description: 'Describe the exact mechanism and business value delivered by this feature.',
        target_trigger: 'Organizations experiencing specific workflow bottlenecks.',
        pitch_angle: 'Position this feature as the direct solution to their announced roadmap.'
      });
      renderFeaturesBuilder();
      showToast('New capability pillar added');
    }

    function removeFeatureRow(idx) {
      SoundFX.playClick();
      if (productFeaturesList.length <= 1) {
        alert('You need at least one feature so the agent knows what to pitch.');
        return;
      }
      productFeaturesList.splice(idx, 1);
      renderFeaturesBuilder();
      showToast('Feature removed');
    }

    function updateFeatureData(idx, field, value) {
      if (productFeaturesList[idx]) {
        productFeaturesList[idx][field] = value;
        if (field === 'name') {
          const lbl = document.getElementById('feat-title-label-' + idx);
          if (lbl) lbl.innerText = value || 'Untitled Feature';
        }
      }
    }

    // =========================================================================
    // Live Market Demand Matcher (Feature-to-Company Matching)
    // =========================================================================
    let currentMarketMatches = [];

    let currentCategoryFilter = 'all';

    async function triggerMarketMatch(category = 'all', customCompany = '') {
      SoundFX.playSend();
      currentCategoryFilter = category;
      showToast(customCompany ? `Scanning demand & feature fit for ${customCompany}...` : 'Evaluating major software buyers & feature fit...');

      switchTab('home');
      const section = document.getElementById('market-matcher-results-section');
      const grid = document.getElementById('market-matcher-grid');
      if (section && grid) {
        section.style.display = 'block';
        grid.innerHTML = `
          <div style="grid-column:1/-1; padding:32px; text-align:center; background:#ffffff; border-radius:var(--radius-lg); border:1px solid var(--border-hairline);">
            <div style="font-size:16px; font-weight:600; color:var(--color-ink); margin-bottom:8px;">
              ⚡ Searching Live Web &amp; Evaluating Product-Market Fit...
            </div>
            <p style="font-size:13px; color:var(--text-muted); max-width:540px; margin:0 auto;">
              Discovering real target companies dynamically matching your saved product settings and verifying executive contacts via live search.
            </p>
          </div>
        `;
        section.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }

      // Update category filter active class
      document.querySelectorAll('.btn-category-filter').forEach(btn => {
        if (btn.getAttribute('data-cat') === category) {
          btn.classList.add('active');
        } else {
          btn.classList.remove('active');
        }
      });

      try {
        const res = await fetch('/api/match-product', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ category, custom_company: customCompany })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error') {
          throw new Error(data.error || `HTTP ${res.status}`);
        }
        if (data.status === 'ok' && data.matches && data.matches.length > 0) {
          currentMarketMatches = data.matches;
          renderMarketMatches(data.matches);
          SoundFX.playSuccess();
          showToast(`Found ${data.matches.length} high-fit enterprise target${data.matches.length === 1 ? '' : 's'}`);
          const countBadge = document.getElementById('market-matches-count-badge');
          if (countBadge) countBadge.innerText = `${data.matches.length} TARGET${data.matches.length === 1 ? '' : 'S'} EVALUATED`;
        } else {
          if (grid) {
            const msg = data.warning || (customCompany
              ? `Could not verify public decision-makers for "${escapeHtml(customCompany)}" via DuckDuckGo. Try Company Discovery for manual recon or check another target.`
              : `No high-confidence matches found for category "${escapeHtml(category)}". Try selecting "All Major Buyers".`);
            grid.innerHTML = `
              <div style="grid-column:1/-1; padding:24px; text-align:center; color:var(--text-muted);">
                ${msg}
              </div>
            `;
          }
          const countBadge = document.getElementById('market-matches-count-badge');
          if (countBadge) countBadge.innerText = '0 MATCHES';
        }
      } catch (err) {
        console.error(err);
        if (grid) {
          grid.innerHTML = `<div class="error-box" style="grid-column:1/-1;">Error matching market demand: ${escapeHtml(err.message)}</div>`;
        }
      }
    }

    function scanCustomCompanyDemand() {
      const input = document.getElementById('market-matcher-custom-input');
      if (!input) return;
      const val = input.value.trim();
      if (!val) {
        showToast('Enter a company name (e.g. Figma, Palantir, Databricks)');
        input.focus();
        return;
      }
      triggerMarketMatch('all', val);
    }

    function closeMarketMatchResults() {
      SoundFX.playClick();
      const section = document.getElementById('market-matcher-results-section');
      if (section) section.style.display = 'none';
    }

    function renderMarketMatches(matches) {
      const grid = document.getElementById('market-matcher-grid');
      if (!grid) return;

      grid.innerHTML = matches.map((m, idx) => {
        const feat = m.matched_feature || {};
        return `
          <div class="matcher-card">
            <div class="matcher-card-header">
              <div style="flex:1;">
                <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                  <span style="width:9px; height:9px; border-radius:50%; background:#22c55e; display:inline-block;"></span>
                  <strong style="font-size:16px; color:var(--color-ink);">${escapeHtml(m.company)}</strong>
                  <span class="matcher-fit-badge">⚡ ${m.fit_score}% FIT SCORE</span>
                  <span style="font-size:10.5px; font-weight:600; color:var(--text-muted); background:var(--surface-deep); padding:2px 8px; border-radius:var(--radius-pill); border:1px solid var(--border-hairline);">${escapeHtml(m.category || 'Enterprise')}</span>
                </div>
                <div style="font-size:12.5px; color:var(--text-muted); margin-top:4px;">
                  ${escapeHtml(m.overview)}
                </div>
              </div>
            </div>

            <div class="matcher-feature-tag">
              <div style="font-size:10.5px; font-weight:700; text-transform:uppercase; letter-spacing:0.5px; color:var(--brand-teal); margin-bottom:3px;">
                Target Feature Fit:
              </div>
              <div style="font-size:13px; font-weight:700; color:var(--color-ink);">
                ${escapeHtml(feat.name || 'Core Capability')}
              </div>
              <div style="font-size:12px; color:var(--color-body); margin-top:2px;">
                ${escapeHtml(feat.headline || '')}
              </div>
            </div>

            <div style="margin:12px 0; font-size:12.5px; line-height:1.55; color:var(--color-body); background:#ffffff; border:1px solid var(--border-hairline); border-radius:var(--radius-md); padding:10px 12px;">
              <strong style="color:var(--color-ink); display:block; margin-bottom:4px; font-size:11.5px; text-transform:uppercase; letter-spacing:0.4px;">
                Why This Feature Increases Reply Rate:
              </strong>
              ${escapeHtml(m.relevance_reason || '')}
            </div>

            <div style="margin-bottom:12px; font-size:12px; line-height:1.5; color:var(--text-secondary); background:rgba(254, 243, 199, 0.4); border-left:3px solid var(--brand-yellow); padding:8px 10px; border-radius:0 var(--radius-sm) var(--radius-sm) 0;">
              <span style="font-weight:600; color:var(--color-ink);">Tailored Pitch Hook:</span> "${escapeHtml(m.recommended_hook || '')}"
            </div>

            <div class="matcher-footer-row">
              <div>
                <div style="font-size:12.5px; font-weight:600; color:var(--color-ink);">${escapeHtml(m.prospect_name)}</div>
                <div style="font-size:11.5px; color:var(--text-muted);">${escapeHtml(m.prospect_role)}</div>
              </div>
              <button class="btn-clay-pill-accent" onclick="launchMatchedProspect(${idx}, this)" style="padding:7px 14px; font-size:12px;">
                <span>Draft Tailored Pitch →</span>
              </button>
            </div>
          </div>
        `;
      }).join('');
    }

    async function launchMatchedProspect(matchIndex, btnEl) {
      if (!currentMarketMatches || !currentMarketMatches[matchIndex]) return;
      const m = currentMarketMatches[matchIndex];
      if (btnEl) { btnEl.disabled = true; btnEl.innerHTML = '<span>Drafting...</span>'; }

      SoundFX.playSend();
      showToast(`Initiating feature-tailored outreach for ${m.prospect_name} at ${m.company}...`);

      const dossier = m.context_dossier ? { ...m.context_dossier } : {};
      dossier.feature_fit = {
        feature: m.matched_feature?.name || 'Autonomous Outreach',
        headline: m.matched_feature?.headline || '',
        why_it_fits: m.relevance_reason || '',
        tailored_pitch_hook: m.recommended_hook || '',
        fit_score: m.fit_score || 90
      };

      try {
        const res = await fetch('/api/launch-prospect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            company: m.company,
            name: m.prospect_name,
            designation: m.prospect_role,
            context_dossier: dossier
          })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error' || !data.lead_id) {
          throw new Error(data.error || 'Could not draft pitch');
        }
        SoundFX.playSuccess();
        showToast(`Touch #1 drafted for ${m.prospect_name}`);
        await loadLeads();
        await selectLead(data.lead_id);
      } catch (err) {
        showToast(`Error drafting: ${err.message}`);
        if (btnEl) { btnEl.disabled = false; btnEl.innerHTML = '<span>Draft Tailored Pitch →</span>'; }
      }
    }

    function switchTab(tabId) {
      SoundFX.playClick();
      document.querySelectorAll('.tab-section').forEach(el => el.classList.remove('active'));
      document.querySelectorAll('.nav-btn').forEach(el => el.classList.remove('active'));
      document.querySelectorAll('.top-nav-link').forEach(el => el.classList.remove('active'));

      const targetTab = document.getElementById('tab-' + tabId);
      if (targetTab) targetTab.classList.add('active');

      document.querySelectorAll('.nav-btn').forEach(btn => {
        const attr = btn.getAttribute('onclick') || '';
        if (attr.includes("'" + tabId + "'")) {
          btn.classList.add('active');
        }
      });

      document.querySelectorAll('.top-nav-link').forEach(btn => {
        const attr = btn.getAttribute('onclick') || '';
        if (attr.includes("'" + tabId + "'")) {
          btn.classList.add('active');
        }
      });

      const titles = {
        'home': { title: 'Overview', sub: 'Autonomous GTM & Outbound Engine: DuckDuckGo RAG, Feature-Fit Matching, 1-Click Dispatch' },
        'chat': { title: 'Agent Chatbot', sub: 'Autonomous multi-touch outreach with human authorization' },
        'discovery': { title: 'Company discovery', sub: 'DuckDuckGo RAG search with decision-maker verification' },
        'leads': { title: 'Leads and pipeline', sub: 'Persistent prospect state machine in SQLite' },
        'detail': { title: 'RAG dossier and sequence', sub: 'Verified facts and cadence controls' },
        'analytics': { title: 'Outbound & Email Analytics', sub: 'Live pipeline conversion funnel, touch status, and reply attribution' },
        'settings': { title: 'Product settings', sub: 'Strict grounding profile for all outbound messages' },
        'logs': { title: 'Decision logs', sub: 'Autonomous decision reasoning trail' }
      };

      const meta = titles[tabId] || { title: 'Overview', sub: 'Autonomous GTM & Outbound Engine' };
      document.getElementById('view-title').innerText = meta.title;
      document.getElementById('header-breadcrumb').innerText = meta.sub;

      if (tabId === 'home') loadHomeKpis();
      if (tabId === 'analytics') loadAnalytics();
      if (tabId === 'leads') loadLeads();
      if (tabId === 'logs') loadLogs();
      if (tabId === 'settings') loadSettings();
      if (tabId === 'detail') {
        if (activeLeadId) {
          selectLead(activeLeadId);
        } else {
          loadLatestLead();
        }
      }
    }

    async function loadAnalytics() {
      try {
        const kpisRes = await fetch('/api/kpis');
        const kpis = await kpisRes.json();
        if (!kpisRes.ok || kpis.status === 'error') {
          throw new Error(kpis.error || 'Failed to load analytics');
        }

        const totalLeads = kpis.total_leads || 0;
        const totalTouches = kpis.total_touches || 0;
        const sentCount = kpis.sent_count || 0;
        const awaitingCount = kpis.awaiting_count || 0;
        const replyCount = kpis.reply_count || 0;
        const escalatedCount = kpis.escalated_count || 0;

        const elLeads = document.getElementById('analytics-total-leads');
        const elSubLeads = document.getElementById('analytics-sub-leads');
        const elSent = document.getElementById('analytics-touches-sent');
        const elSubTouches = document.getElementById('analytics-sub-touches');
        const elReply = document.getElementById('analytics-reply-rate');
        const elSubReplies = document.getElementById('analytics-sub-replies');
        const elEscalated = document.getElementById('analytics-escalated-count');
        const elSubConv = document.getElementById('analytics-sub-conversion');
        const elFunnelBadge = document.getElementById('analytics-funnel-badge');

        if (elLeads) elLeads.innerText = totalLeads;
        if (elSubLeads) elSubLeads.innerText = `${totalTouches} total touch${totalTouches === 1 ? '' : 'es'} drafted`;
        if (elSent) elSent.innerText = sentCount;
        if (elSubTouches) elSubTouches.innerText = `${awaitingCount} awaiting human approval`;
        if (elReply) elReply.innerText = kpis.reply_rate || '0.0%';
        if (elSubReplies) elSubReplies.innerText = `${replyCount} inbound repl${replyCount === 1 ? 'y' : 'ies'} recorded`;
        if (elEscalated) elEscalated.innerText = escalatedCount;
        if (elSubConv) elSubConv.innerText = `${kpis.conversion_rate || '0.0%'} lead escalation rate`;
        if (elFunnelBadge) elFunnelBadge.innerText = `${totalLeads} LEAD${totalLeads === 1 ? '' : 'S'}`;

        const funnelBody = document.getElementById('analytics-funnel-body');
        if (funnelBody) {
          const pct = (val) => totalLeads > 0 ? Math.min(100, Math.round((val / totalLeads) * 100)) : 0;
          const researchedCount = totalLeads;
          const draftedLeads = (kpis.stream_rows || []).filter(r => r.touch_status !== 'NONE').length;
          const sentLeads = (kpis.stream_rows || []).filter(r => r.touch_status === 'SENT' || r.lead_status === 'IN_SEQUENCE' || r.lead_status === 'ESCALATED').length;
          const repliedLeads = (kpis.stream_rows || []).filter(r => r.reply_status !== 'PENDING_REPLY' && r.reply_status !== 'DRAFT_HOLD').length;

          const stages = [
            { label: '1. Researched Leads (DuckDuckGo RAG)', count: researchedCount, w: totalLeads > 0 ? 100 : 0, color: 'linear-gradient(90deg, #2563eb, #3b82f6)' },
            { label: '2. Sequence Touches Drafted', count: draftedLeads, w: pct(draftedLeads), color: 'linear-gradient(90deg, #0d9488, #14b8a6)' },
            { label: '3. Approved & Dispatched', count: sentLeads, w: pct(sentLeads), color: 'linear-gradient(90deg, #7c3aed, #a855f7)' },
            { label: '4. Inbound Replies Received', count: repliedLeads, w: pct(repliedLeads), color: 'linear-gradient(90deg, #ea580c, #f97316)' },
            { label: '5. Positive / Escalated to Human', count: escalatedCount, w: pct(escalatedCount), color: 'linear-gradient(90deg, #16a34a, #22c55e)' }
          ];

          funnelBody.innerHTML = stages.map(s => `
            <div>
              <div style="display:flex; justify-content:space-between; font-size:12.5px; margin-bottom:5px;">
                <span style="color:var(--color-ink); font-weight:600;">${s.label}</span>
                <span style="font-family:var(--font-mono); font-weight:700;">${s.count} (${s.w}%)</span>
              </div>
              <div style="height:8px; background:var(--color-surface-card); border-radius:4px; overflow:hidden;">
                <div style="width:${s.w}%; height:100%; background:${s.color}; border-radius:4px; transition:width 0.3s ease;"></div>
              </div>
            </div>
          `).join('');
        }

        const breakdownBody = document.getElementById('analytics-breakdown-body');
        if (breakdownBody) {
          const features = Array.isArray(productFeaturesList) ? productFeaturesList : [];
          if (features.length > 0) {
            const colors = ['#7c3aed', '#0d9488', '#2563eb', '#ea580c'];
            breakdownBody.innerHTML = features.slice(0, 4).map((f, idx) => `
              <div style="background:var(--color-surface-soft); padding:10px 14px; border-radius:var(--radius-md); border-left:4px solid ${colors[idx % colors.length]};">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                  <strong style="font-size:12.5px; color:var(--color-ink);">${escapeHtml(f.name)}</strong>
                  <span style="font-family:var(--font-mono); font-weight:600; color:${colors[idx % colors.length]}; font-size:11px;">ACTIVE PILLAR</span>
                </div>
                <div style="font-size:11.5px; color:var(--text-muted); margin-top:2px;">
                  ${escapeHtml(f.target_trigger || f.headline || '')}
                </div>
              </div>
            `).join('');
          } else {
            breakdownBody.innerHTML = '<div style="color:var(--text-muted); font-size:13px;">Configure product capabilities in Product Settings to enable feature-fit attribution.</div>';
          }
        }

        const streamBody = document.getElementById('analytics-stream-body');
        if (streamBody) {
          const rows = kpis.stream_rows || [];
          if (!rows.length) {
            streamBody.innerHTML = `
              <tr>
                <td colspan="7" style="text-align:center; padding:28px; color:var(--text-muted);">
                  No outreach leads recorded yet. Launch research via <a href="#" onclick="event.preventDefault(); switchTab('chat');" style="color:var(--color-ink); font-weight:600; text-decoration:underline;">Chat &amp; Console</a> or load a Demo Lead.
                </td>
              </tr>
            `;
          } else {
            streamBody.innerHTML = rows.map(r => {
              const touchBadgeCls = r.touch_status === 'SENT' ? 'badge-SENT' : (r.touch_status === 'AWAITING_APPROVAL' ? 'badge-AWAITING_APPROVAL' : 'badge-QUEUED');
              const replyBadgeCls = r.reply_status === 'INTERESTED' ? 'badge-POSITIVE_REPLY' : (r.reply_status === 'PENDING_REPLY' ? 'badge-QUEUED' : 'badge-AWAITING_APPROVAL');
              return `
                <tr>
                  <td>
                    <strong style="color:var(--color-ink); font-size:13px;">${escapeHtml(r.name)}</strong>
                    <div style="font-size:11px; color:var(--text-muted);">${escapeHtml(r.role)}</div>
                  </td>
                  <td>
                    <span style="font-weight:600; color:var(--text-primary);">${escapeHtml(r.company)}</span>
                  </td>
                  <td>
                    <span style="display:inline-flex; align-items:center; gap:5px; font-size:11.5px; font-weight:600; color:var(--brand-teal); background:var(--color-surface-soft); padding:2px 8px; border-radius:var(--radius-pill); border:1px solid var(--border-hairline);">
                      <span>⚡ ${escapeHtml(r.feature)}</span>
                      <span style="color:var(--text-muted);">(${escapeHtml(r.fit)})</span>
                    </span>
                  </td>
                  <td>
                    <span style="font-family:var(--font-mono); font-size:11.5px;">${escapeHtml(r.cadence)}</span>
                  </td>
                  <td>
                    <span class="badge ${touchBadgeCls}" style="font-size:10px;">
                      ${escapeHtml(r.touch_status.replace(/_/g, ' '))}
                    </span>
                  </td>
                  <td>
                    <span class="badge ${replyBadgeCls}" style="font-size:10px;">
                      ${escapeHtml(r.reply_status.replace(/_/g, ' '))}
                    </span>
                  </td>
                  <td>
                    <button class="btn-secondary" onclick="selectLead(${Number(r.lead_id)})" style="padding:4px 8px; height:auto; font-size:11px;">
                      <span>View Sequence</span>
                    </button>
                  </td>
                </tr>
              `;
            }).join('');
          }
        }
      } catch (err) {
        console.error('loadAnalytics error:', err);
        showToast('Error loading analytics: ' + err.message);
      }
    }

    async function loadHomeKpis() {
      try {
        const res = await fetch('/api/leads');
        const leads = await res.json();
        if (Array.isArray(leads)) {
          allLoadedLeads = leads;
          const total = leads.length;
          const seq = leads.filter(l => l.status === 'IN_SEQUENCE').length;
          const won = leads.filter(l => l.status === 'ESCALATED' || l.status === 'WON').length;
          const totalEl = document.getElementById('kpi-home-total');
          const seqEl = document.getElementById('kpi-home-sequence');
          const wonEl = document.getElementById('kpi-home-won');
          if (totalEl) totalEl.innerText = total;
          if (seqEl) seqEl.innerText = seq;
          if (wonEl) wonEl.innerText = won;
          const badgeEl = document.getElementById('sidebar-leads-count');
          if (badgeEl) badgeEl.innerText = total;
        }
      } catch (err) {
        console.warn('Could not load home KPIs:', err);
      }
    }

    async function loadLatestLead() {
      try {
        const res = await fetch('/api/leads');
        const leads = await res.json();
        allLoadedLeads = leads;
        updateKpis(leads);
        if (leads && leads.length > 0) {
          const latest = leads.reduce((prev, curr) => (prev.id > curr.id) ? prev : curr);
          selectLead(latest.id);
        } else {
          document.getElementById('detail-empty').style.display = 'block';
          document.getElementById('detail-content').style.display = 'none';
        }
      } catch (e) {
        console.error('Error loading latest lead:', e);
      }
    }

    async function checkHealth() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        const statusEl = document.getElementById('ollama-status-text');
        const modelEl = document.getElementById('ollama-model-text');
        if (data.ollama_connected) {
          statusEl.innerText = 'Connected';
          statusEl.style.color = 'var(--semantic-positive)';
        } else {
          statusEl.innerText = 'Fallback mode';
          statusEl.style.color = 'var(--semantic-warning)';
        }
        const provider = data.provider || 'Local Ollama';
        modelEl.innerText = provider + ' • ' + (data.ollama_model || 'llama3');
      } catch (e) {
        console.error(e);
      }
    }

    async function loadSettings() {
      try {
        const res = await fetch('/api/settings');
        const data = await res.json();
        document.getElementById('setting-product-name').value = data.product_name || '';
        document.getElementById('setting-what-it-does').value = data.what_it_does || '';
        document.getElementById('setting-sender-name').value = data.sender_name || '';
        document.getElementById('setting-company-name').value = data.company_name || '';
        document.getElementById('setting-calendly').value = data.calendly_link || '';
        const nvInput = document.getElementById('setting-nvidia-key');
        const gmInput = document.getElementById('setting-gemini-key');
        if (nvInput) nvInput.placeholder = data.has_nvidia_key ? '•••••••• Saved (enter new key to replace)' : 'nvapi-... (Recommended for Llama-3.3-70B)';
        if (gmInput) gmInput.placeholder = data.has_gemini_key ? '•••••••• Saved (enter new key to replace)' : 'AIza... (Best for strict JSON parsing)';

        let parsedFeatures = data.product_features;
        if (typeof parsedFeatures === 'string') {
          try { parsedFeatures = JSON.parse(parsedFeatures); } catch (e) { parsedFeatures = []; }
        }
        if (parsedFeatures && Array.isArray(parsedFeatures) && parsedFeatures.length > 0) {
          productFeaturesList = parsedFeatures;
        } else {
          productFeaturesList = [
            {
              id: "feat_rag_recon",
              name: "Autonomous RAG Market Recon",
              headline: "Real-Time Company & Leadership Intelligence",
              description: "Scrapes DuckDuckGo live web search to verify executive leadership, recent funding milestones, and product announcements before outreach.",
              target_trigger: "Companies scaling AI infrastructure, launching hardware, or expanding leadership teams.",
              pitch_angle: "Cite verified public news with 100% accuracy to establish instant executive credibility."
            },
            {
              id: "feat_direct_email",
              name: "1-Click Direct Email Dispatch",
              headline: "Native Gmail & Mailto Workflow Without API Keys",
              description: "One-click native mailto & Gmail compose links generated immediately below drafted copy for instantaneous human review & send.",
              target_trigger: "High-volume sales teams seeking frictionless email dispatch without complex SMTP relay or API tokens.",
              pitch_angle: "Eliminate API setup friction and review/send high-impact emails straight from your browser."
            },
            {
              id: "feat_pipeline_governance",
              name: "Finite State Pipeline Governance",
              headline: "Zero-Loss Lead Progression & Compliance Tracking",
              description: "Strict 4-stage deterministic finite state machine (NEW -> AWAITING_APPROVAL -> IN_SEQUENCE -> RESPONDED/ESCALATED) ensuring no lead slips through cracks.",
              target_trigger: "Enterprises concerned about rogue autonomous email spam and pipeline auditability.",
              pitch_angle: "Ensure 100% human-in-the-loop compliance with mathematical pipeline guarantees."
            },
            {
              id: "feat_cadence_sequencer",
              name: "Multi-Touch Cadence Sequencer",
              headline: "Omnichannel Email & LinkedIn Cadence Scheduling",
              description: "Dynamic 4-touch cadence (Opening Value -> Contextual Case Study -> Value Validation -> Breakaway Soft Close) with auto-advancing delays.",
              target_trigger: "B2B sales teams struggling with follow-up consistency and personalized outreach workflows.",
              pitch_angle: "Maintain consistent, value-driven multi-touch follow-up cadences tailored to prospect context."
            }
          ];
        }

        renderFeaturesBuilder();
        updateSettingsPreview();
      } catch (e) {
        console.error(e);
      }
    }

    function updateSettingsPreview() {
      const prod = document.getElementById('setting-product-name').value.trim() || '[Product name]';
      const sender = document.getElementById('setting-sender-name').value.trim() || '[Sender name]';
      const comp = document.getElementById('setting-company-name').value.trim() || '[Company name]';
      const cal = document.getElementById('setting-calendly').value.trim() || 'https://cal.com/meeting';
      
      const preview = `Best regards,<br><strong>${escapeHtml(sender)}</strong><br>${escapeHtml(comp)} | ${escapeHtml(prod)}<br><a href="${escapeHtml(cal)}" target="_blank" style="color:var(--accent);">${escapeHtml(cal)}</a>`;
      document.getElementById('settings-signature-preview').innerHTML = preview;
    }

    async function saveSettings(silent = false) {
      if (!silent) SoundFX.playClick();
      try {
        const payload = {
          product_name: document.getElementById('setting-product-name').value.trim(),
          what_it_does: document.getElementById('setting-what-it-does').value.trim(),
          sender_name: document.getElementById('setting-sender-name').value.trim(),
          company_name: document.getElementById('setting-company-name').value.trim(),
          calendly_link: document.getElementById('setting-calendly').value.trim(),
          product_features: productFeaturesList
        };
        const nvVal = (document.getElementById('setting-nvidia-key')?.value || '').trim();
        const gmVal = (document.getElementById('setting-gemini-key')?.value || '').trim();
        if (nvVal) payload.nvidia_api_key = nvVal;
        if (gmVal) payload.gemini_api_key = gmVal;

        const res = await fetch('/api/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (!res.ok || data.status !== 'ok') {
          throw new Error(data.error || 'Failed to save settings');
        }
        if (nvVal) document.getElementById('setting-nvidia-key').value = '';
        if (gmVal) document.getElementById('setting-gemini-key').value = '';
        await checkHealth();
        if (!silent) {
          SoundFX.playSuccess();
          showToast('Settings & AI configuration saved');
          const statusMsg = document.getElementById('settings-save-status');
          statusMsg.style.display = 'inline';
          setTimeout(() => { statusMsg.style.display = 'none'; }, 2400);
        }
        return true;
      } catch (err) {
        showToast('Error saving settings: ' + err.message);
        return false;
      }
    }

    async function saveSettingsAndFindMatches() {
      await saveSettings(true);
      switchTab('home');
      await triggerMarketMatch();
    }

    async function loadDemoLead(type) {
      SoundFX.playClick();
      showToast(`Loading demo lead (${type})...`);
      try {
        const res = await fetch('/api/demo-lead', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ type })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error' || !data.lead_id) {
          throw new Error(data.error || 'Failed to load demo lead');
        }
        SoundFX.playSuccess();
        showToast(`Lead #${data.lead_id} loaded`);
        await loadLeads();
        await selectLead(data.lead_id);
      } catch (err) {
        showToast('Error loading demo lead: ' + err.message);
      }
    }

    function setDiscoveryInput(company, isDemo = null) {
      document.getElementById('discovery-company-input').value = company;
      if (isDemo !== null) {
        document.getElementById('discovery-demo-mode').checked = isDemo;
      }
      runCompanyDiscovery();
    }

    async function runCompanyDiscovery() {
      SoundFX.playClick();
      const input = document.getElementById('discovery-company-input');
      const company = input.value.trim();
      if (!company) { alert('Please enter a company name.'); return; }
      const isDemo = document.getElementById('discovery-demo-mode').checked;
      const mode = isDemo ? 'demo' : 'live';

      const progressBox = document.getElementById('discovery-progress');
      const resultsBox = document.getElementById('discovery-results');
      const stageText = document.getElementById('discovery-stage-text');
      const substageText = document.getElementById('discovery-substage-text');
      
      stageText.innerText = `Researching ${company}...`;
      substageText.innerText = '1. Web Intelligence Retrieval ➔ 2. RAG Ranking ➔ 3. Executive Role Verification Gate';

      progressBox.style.display = 'block';
      resultsBox.style.display = 'none';

      try {
        const res = await fetch('/api/discover', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ company, mode })
        });
        const data = await res.json();
        progressBox.style.display = 'none';
        latestDiscoveryData = data;
        renderDiscoveryResults(data);
        SoundFX.playReceive();
      } catch (err) {
        progressBox.style.display = 'none';
        resultsBox.style.display = 'block';
        resultsBox.innerHTML = `<div class="error-box">Error during discovery: ${err.message}</div>`;
      }
    }

    function renderDiscoveryResults(data) {
      const box = document.getElementById('discovery-results');
      box.style.display = 'block';
      box.innerHTML = '';

      if (data.status === 'SEARCH_FAILED') {
        box.innerHTML = `
          <div style="background:var(--surface-card); border:1px solid var(--border-hairline); border-radius:var(--radius-md); padding:16px; margin-bottom:14px;">
            <div style="display:flex; justify-content:space-between; align-items:center;">
              <strong style="font-size:14px; color:var(--text-primary);">Search status: Connection timed out</strong>
              <span class="badge">SEARCH STATUS: FAILED</span>
            </div>
            <p style="margin-top:6px; color:var(--text-secondary); font-size:12.5px;">${data.search_error || 'Search connection timed out or failed to reach web search service.'}</p>
            <div style="margin-top:10px; padding:8px 12px; background:var(--surface-deep); border-radius:var(--radius-sm); border:1px solid var(--border-hairline); font-size:11.5px; color:var(--text-muted);">
              <strong>Anti-hallucination policy:</strong> Zero artificial or unverified employee names were generated.
            </div>
            <div style="margin-top:12px; display:flex; gap:10px; align-items:center;">
              <button onclick="setDiscoveryInput('NVIDIA');" class="btn-primary" style="font-size:12px; height:28px; padding:0 10px; cursor:pointer;">Research verified preset (NVIDIA)</button>
              <span style="font-size:11px; color:var(--text-muted);">Timestamp: ${data.retrieval_timestamp || 'LIVE'}</span>
            </div>
          </div>
        `;
        return;
      }

      if (data.status === 'NOT_FOUND' || (data.company_overview === 'NOT FOUND' && (!data.prospects || !data.prospects.length))) {
        box.innerHTML = `
          <div class="error-box">
            <strong>NOT FOUND:</strong> ${data.search_warning || 'Could not verify public leadership or company overview for this company.'}
            <br><small style="color:var(--text-muted);">Zero artificial employee names were invented.</small>
            <br><small style="color:var(--text-muted);">Search status: ${data.search_status} | Timestamp: ${data.retrieval_timestamp}</small>
          </div>
        `;
        return;
      }

      let html = '';
      html += `
        <div style="background:var(--surface-card); border:1px solid var(--border-hairline); padding:10px 14px; border-radius:var(--radius-md); margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
          <div style="display:flex; align-items:center; gap:8px;">
            <span class="status-indicator"></span>
            <span style="font-weight:600; color:var(--text-primary); font-size:12.5px;">VERIFIED COMPANY RESEARCH</span>
            <span style="font-size:11.5px; color:var(--text-muted); margin-left:6px;">Status: <strong>${data.search_status || 'SUCCESS'}</strong></span>
          </div>
          <span style="font-size:11px; color:var(--text-muted); font-family:var(--font-mono);">Timestamp: ${data.retrieval_timestamp || 'LIVE'}</span>
        </div>
      `;

      html += `
        <div class="panel-box">
          <div style="display:flex; justify-content:space-between; align-items:flex-start;">
            <div>
              <h3 style="font-size:18px; font-weight:600; color:var(--text-primary);">${data.company_name}</h3>
              <p style="margin-top:6px; font-size:13px; color:var(--text-secondary); line-height:1.6;">${data.company_overview}</p>
            </div>
            <span class="badge badge-LIVE">VERIFIED RESEARCH</span>
          </div>
          ${data.search_warning ? `<div class="warning-box" style="margin-top:12px;">Notice: ${data.search_warning}</div>` : ''}
        </div>
      `;

      if (data.recent_announcements && data.recent_announcements.length) {
        html += `
          <div class="panel-box">
            <div class="panel-title"><span>Recent public announcements and context</span></div>
            <ul style="padding-left:18px; font-size:12.5px; line-height:1.6;">
        `;
        data.recent_announcements.forEach(a => {
          html += `
            <li style="margin-bottom:8px;">
              <strong style="color:var(--text-primary);">${a.title}</strong><br>
              <span style="color:var(--text-secondary);">${a.snippet || ''}</span><br>
              <div style="margin-top:2px; font-size:11.5px; display:flex; gap:10px;">
                ${a.url ? `<a href="${a.url}" target="_blank" class="source-link">Source: ${a.url}</a>` : ''}
                <span style="color:var(--text-muted); font-family:var(--font-mono);">${data.retrieval_timestamp}</span>
              </div>
            </li>
          `;
        });
        html += `</ul></div>`;
      }

      if (data.feature_fit && data.feature_fit.matched_feature) {
        const ff = data.feature_fit;
        const mf = ff.matched_feature;
        html += `
          <div class="panel-box" style="border:1.5px solid var(--brand-teal); background:var(--brand-mint); padding:16px;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
              <span class="carousel-slide-badge" style="background:#ffffff; color:var(--brand-teal); font-weight:700;">
                ⚡ PRODUCT CAPABILITY FIT: ${ff.fit_score || 90}%
              </span>
              <span style="font-size:11.5px; font-weight:600; color:var(--brand-teal); font-family:var(--font-mono);">
                RECOMMENDED OUTREACH ANGLE
              </span>
            </div>
            <h4 style="font-size:16px; font-weight:600; color:var(--color-ink); margin:0 0 4px 0;">
              Best Fit Feature: ${escapeHtml(mf.name || 'Core Capability')}
            </h4>
            <div style="font-size:13px; color:var(--color-body); margin-bottom:10px;">
              ${escapeHtml(mf.headline || '')}
            </div>
            <div style="font-size:12.5px; line-height:1.55; color:var(--color-ink); background:#ffffff; padding:10px 14px; border-radius:var(--radius-sm); border:1px solid rgba(13, 148, 136, 0.2); margin-bottom:10px;">
              <strong style="color:var(--brand-teal); font-size:11.5px; text-transform:uppercase; letter-spacing:0.4px; display:block; margin-bottom:4px;">Why this feature drives higher response for ${escapeHtml(data.company_name)}:</strong>
              ${escapeHtml(ff.relevance_reason || '')}
            </div>
            ${ff.recommended_hook ? `
              <div style="font-size:12px; color:var(--text-secondary); line-height:1.5; background:rgba(255,255,255,0.7); padding:8px 12px; border-radius:var(--radius-sm); border-left:3px solid var(--brand-teal);">
                <strong style="color:var(--color-ink);">Suggested Hook:</strong> "${escapeHtml(ff.recommended_hook)}"
              </div>
            ` : ''}
          </div>
        `;
      }

      html += `
        <div class="panel-box">
          <div class="panel-title">
            <span>Public decision-makers and role verification</span>
          </div>
          <p style="font-size:12px; color:var(--text-muted); margin-bottom:12px;">
            Cross-referenced against public sources. If a designation cannot be verified, it is displayed as "Role not verified".
          </p>
      `;

      if (!data.prospects || !data.prospects.length) {
        html += `<div style="background:var(--surface-deep); border:1px solid var(--border-hairline); color:var(--text-primary); padding:12px; border-radius:var(--radius-sm);"><strong>Prospects: NOT FOUND</strong> (No verified executive names discovered)</div>`;
      } else {
        data.prospects.forEach((p, idx) => {
          let roleDisplay = '';
          if (p.verification_status === 'ROLE_NOT_VERIFIED' || p.designation === 'Role not verified') {
            roleDisplay = `<span style="color:var(--text-muted); font-weight:500;">• Role not verified</span> <span class="badge">ROLE NOT VERIFIED</span>`;
          } else if (p.verification_status === 'CONFLICTING_SOURCES' || (p.designation && p.designation.includes('Conflicting sources'))) {
            roleDisplay = `<span style="color:var(--text-primary); font-weight:500;">• Conflicting sources – manual verification required</span> <span class="badge badge-AWAITING_APPROVAL">CONFLICTING SOURCES</span>`;
          } else {
            roleDisplay = `<span style="color:var(--text-primary); font-size:12.5px; font-weight:500;">• ${p.designation}</span> <span class="badge badge-LIVE">VERIFIED</span>`;
          }

          html += `
            <div class="prospect-card">
              <div style="flex:1;">
                <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                  <strong style="font-size:14px; color:var(--text-primary);">${p.name}</strong>
                  ${roleDisplay}
                </div>
                <div style="font-size:12px; color:var(--text-secondary); margin-top:3px;">
                  ${p.professional_relevance || 'Leadership oversight and strategic roadmap'}
                </div>
                <div style="margin-top:5px; font-size:11.5px; display:flex; flex-wrap:wrap; gap:10px; align-items:center;">
                  ${p.source_url ? `<a href="${p.source_url}" target="_blank" class="source-link">Source: ${p.source_title || p.source_url}</a>` : ''}
                  <span style="color:var(--text-muted); font-family:var(--font-mono); font-size:11px;">${p.retrieval_timestamp || data.retrieval_timestamp}</span>
                  <span style="color:var(--text-muted); font-size:11px;">Status: ${p.search_status || data.search_status}</span>
                </div>
              </div>
              <button class="btn-action-sm" onclick="launchDiscoveredProspect(${idx}, this)">Research prospect</button>
            </div>
          `;
        });
      }
      html += `</div>`;
      box.innerHTML = html;
    }

    async function launchDiscoveredProspect(prospectIndex, btnEl) {
      if (!latestDiscoveryData || !latestDiscoveryData.prospects || !latestDiscoveryData.prospects[prospectIndex]) return;
      const p = latestDiscoveryData.prospects[prospectIndex];
      if (btnEl) { btnEl.disabled = true; btnEl.innerText = 'Researching...'; }

      SoundFX.playSend();
      showToast(`Initiating research for ${p.name}...`);
      try {
        const res = await fetch('/api/launch-prospect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            company: latestDiscoveryData.company_name,
            name: p.name,
            designation: p.designation,
            context_dossier: latestDiscoveryData
          })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error' || !data.lead_id) {
          throw new Error(data.error || 'Could not launch prospect');
        }
        SoundFX.playSuccess();
        showToast(`Touch #1 drafted for ${p.name}`);
        await loadLeads();
        await selectLead(data.lead_id);
      } catch (err) {
        showToast(`Error initiating research: ${err.message}`);
        if (btnEl) { btnEl.disabled = false; btnEl.innerText = 'Research prospect'; }
      }
    }

    function updateKpis(leads) {
      document.getElementById('sidebar-leads-count').innerText = leads.length;
      document.getElementById('kpi-total-leads').innerText = leads.length;
      
      const awaiting = leads.filter(l => l.status === 'AWAITING_APPROVAL').length;
      document.getElementById('kpi-awaiting-approval').innerText = awaiting;
      
      const inSeq = leads.filter(l => l.status === 'IN_SEQUENCE').length;
      document.getElementById('kpi-in-sequence').innerText = inSeq;

      const escalated = leads.filter(l => l.status === 'ESCALATED').length;
      document.getElementById('kpi-escalated').innerText = escalated;
    }

    async function loadLeads() {
      try {
        const res = await fetch('/api/leads');
        const leads = await res.json();
        if (!Array.isArray(leads)) return;
        allLoadedLeads = leads;
        updateKpis(leads);
        const totalEl = document.getElementById('kpi-home-total');
        const seqEl = document.getElementById('kpi-home-sequence');
        const wonEl = document.getElementById('kpi-home-won');
        if (totalEl) totalEl.innerText = leads.length;
        if (seqEl) seqEl.innerText = leads.filter(l => l.status === 'IN_SEQUENCE').length;
        if (wonEl) wonEl.innerText = leads.filter(l => l.status === 'ESCALATED' || l.status === 'WON').length;
        renderLeadGrid(leads);
      } catch (err) {
        console.error('loadLeads error:', err);
      }
    }

    function renderLeadGrid(leads) {
      const grid = document.getElementById('lead-grid');
      grid.innerHTML = '';
      if (!leads.length) {
        grid.innerHTML = '<div style="color:var(--text-muted); grid-column:1/-1; padding:32px; text-align:center;">No leads found. Use Company discovery or click Add lead.</div>';
        return;
      }
      leads.forEach(l => {
        const card = document.createElement('div');
        card.className = 'lead-card' + (l.id === activeLeadId ? ' selected' : '');
        card.onclick = () => selectLead(l.id);
        const statusDisplay = l.status === 'AWAITING_APPROVAL' ? 'Draft - Awaiting Approval' : l.status;
        const initials = escapeHtml((l.company || 'CO').slice(0, 2).toUpperCase());
        const touchProgress = Math.min(100, Math.round(((l.current_touch || 0) / 4) * 100));

        card.innerHTML = `
          <div class="lead-card-header">
            <div style="display:flex; align-items:center;">
              <div class="lead-company-avatar">${initials}</div>
              <div>
                <div style="font-weight:600; font-size:14px; color:var(--text-primary);">${escapeHtml(l.name)}</div>
                <div style="color:var(--text-secondary); font-size:12px;">${escapeHtml(l.role || '')} at <strong>${escapeHtml(l.company)}</strong></div>
              </div>
            </div>
            <span class="badge badge-${escapeHtml(l.status)}">${escapeHtml(statusDisplay)}</span>
          </div>
          <div class="lead-cadence-meter">
            <div style="display:flex; justify-content:space-between; font-size:11px; color:var(--text-muted);">
              <span>Touch #${Number(l.current_touch || 0)} of 4</span>
              <span>Next: ${escapeHtml(l.next_touch_date || 'Awaiting review')}</span>
            </div>
            <div class="cadence-progress-track">
              <div class="cadence-progress-fill" style="width:${touchProgress}%;"></div>
            </div>
          </div>
        `;
        grid.appendChild(card);
      });
    }

    function filterLeadCards() {
      const q = document.getElementById('lead-search-filter').value.toLowerCase().trim();
      if (!q) {
        renderLeadGrid(allLoadedLeads);
        return;
      }
      const filtered = allLoadedLeads.filter(l => 
        (l.name && l.name.toLowerCase().includes(q)) ||
        (l.company && l.company.toLowerCase().includes(q)) ||
        (l.role && l.role.toLowerCase().includes(q))
      );
      renderLeadGrid(filtered);
    }

    async function selectLead(id) {
      if (!id) return;
      activeLeadId = id;
      SoundFX.playClick();
      switchTab('detail');
      try {
        const res = await fetch('/api/lead?id=' + encodeURIComponent(id));
        const data = await res.json();
        if (!res.ok || !data || !data.lead) {
          document.getElementById('detail-empty').style.display = 'block';
          document.getElementById('detail-content').style.display = 'none';
          const topDirectBtn = document.getElementById('header-direct-email-btn');
          if (topDirectBtn) topDirectBtn.style.display = 'none';
          if (data && data.error) showToast('Error loading lead: ' + data.error);
          return;
        }
        const lead = data.lead;
        const touches = Array.isArray(data.touches) ? data.touches : [];
        const replies = Array.isArray(data.replies) ? data.replies : [];

        document.getElementById('detail-empty').style.display = 'none';
        document.getElementById('detail-content').style.display = 'block';

        document.getElementById('lead-detail-name').innerText = lead.name || '-';
        const statusDisplay = lead.status === 'AWAITING_APPROVAL' ? 'Draft - Awaiting Approval' : lead.status;
        document.getElementById('lead-detail-subtitle').innerHTML = `
          ${escapeHtml(lead.role || '')} at <strong>${escapeHtml(lead.company || '')}</strong> | Status: <span class="badge badge-${escapeHtml(lead.status)}">${escapeHtml(statusDisplay)}</span> | Cadence: <strong>Touch #${Number(lead.current_touch || 0)}/4</strong>
        `;

        // Dossier
        const d = lead.research_dossier || {};
        const warnArea = document.getElementById('dossier-warning-area');
        warnArea.innerHTML = '';
        if (d.search_warning) {
          warnArea.innerHTML = `<div class="warning-box">Notice: ${escapeHtml(d.search_warning)}</div>`;
        }

        let dHtml = `<p style="margin-bottom:12px;"><strong>Company overview:</strong> <span style="color:var(--text-secondary);">${escapeHtml(d.company_overview || 'NOT FOUND')}</span></p>`;

        const facts = d.facts || [];
        if (!facts.length || (facts.length === 1 && (facts[0].fact === 'NOT FOUND' || facts[0] === 'NOT FOUND'))) {
          dHtml += `<div style="background:var(--surface-deep); border:1px solid var(--border-hairline); color:var(--text-primary); padding:10px 12px; border-radius:var(--radius-sm); margin:8px 0;"><strong>Research facts:</strong> NOT FOUND (No verified public web context found)</div>`;
        } else {
          dHtml += `<h4 style="margin:14px 0 6px; color:var(--text-primary); font-weight:600; font-size:12.5px;">Verified public facts (DuckDuckGo RAG):</h4><ul style="padding-left:18px;">`;
          facts.forEach(f => {
            const factText = (typeof f === 'object' && f !== null) ? (f.fact || '') : f;
            const url = (typeof f === 'object' && f !== null) ? (f.source_url || '') : '';
            const title = (typeof f === 'object' && f !== null) ? (f.source_title || url) : '';
            dHtml += `<li style="margin-bottom:6px;">
              <span>${escapeHtml(factText)}</span><br>
              ${url ? `<a href="${escapeHtml(url)}" target="_blank" class="source-link">Source: ${escapeHtml(title)}</a>` : ''}
            </li>`;
          });
          dHtml += `</ul>`;
        }

        if (d.tailored_hooks && d.tailored_hooks.length && d.tailored_hooks[0] !== 'NOT FOUND') {
          dHtml += `<h4 style="margin:14px 0 4px; color:var(--text-primary); font-weight:600; font-size:12.5px;">Outreach angles:</h4><ul style="padding-left:18px;">`;
          d.tailored_hooks.forEach(h => dHtml += `<li style="margin-bottom:4px; color:var(--text-secondary);">${escapeHtml(h)}</li>`);
          dHtml += `</ul>`;
        }

        document.getElementById('dossier-body').innerHTML = dHtml;

        // Direct Email & Touches
        const recipientEmail = lead.email || ((lead.name || 'contact').toLowerCase().replace(/[^a-z0-9]+/g, '.') + '@' + (lead.company || 'company').toLowerCase().replace(/[^a-z0-9]+/g, '') + '.com');
        const safeRecipient = escapeHtml(recipientEmail);
        currentTouchesById = {};

        const topDirectBtn = document.getElementById('header-direct-email-btn');
        let tHtml = '';
        if (!touches.length) {
          if (topDirectBtn) topDirectBtn.style.display = 'none';
          tHtml = '<p style="color:var(--text-muted); font-size:12.5px;">No touches drafted yet.</p>';
        } else {
          const latestTouch = touches[touches.length - 1];
          const leadSub = latestTouch.subject || ('Thought regarding ' + lead.company);
          const leadBody = latestTouch.content || '';
          const encTo = encodeURIComponent(recipientEmail);
          const encSub = encodeURIComponent(leadSub);
          const encBody = encodeURIComponent(leadBody);
          const topMailto = `mailto:${encTo}?subject=${encSub}&body=${encBody}`;

          if (topDirectBtn) {
            topDirectBtn.href = topMailto;
            topDirectBtn.style.display = 'inline-flex';
            const topTxt = document.getElementById('header-direct-email-text');
            if (topTxt) topTxt.innerText = `Direct email to ${recipientEmail}`;
          }

          touches.forEach(t => {
            const isAwaiting = t.status === 'AWAITING_APPROVAL';
            const tSub = t.subject || ('Thought regarding ' + lead.company);
            const tBody = t.content || '';
            const tEncSub = encodeURIComponent(tSub);
            const tEncBody = encodeURIComponent(tBody);
            const tMailto = `mailto:${encTo}?subject=${tEncSub}&body=${tEncBody}`;
            const tGmail = `https://mail.google.com/mail/?view=cm&fs=1&to=${encTo}&su=${tEncSub}&body=${tEncBody}`;

            currentTouchesById[t.id] = {
              id: t.id,
              leadId: lead.id,
              to: recipientEmail,
              subject: tSub,
              content: tBody
            };

            tHtml += `
              <div class="email-preview-card ${isAwaiting ? 'awaiting-card' : ''}">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; flex-wrap:wrap; gap:6px;">
                  <span style="font-weight:600; color:var(--text-primary); font-size:12.5px; font-family:var(--font-mono);">
                    Touch #${t.touch_number} [${escapeHtml((t.channel || 'EMAIL').toUpperCase())}]
                  </span>
                  <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                    <span class="badge ${isAwaiting ? 'badge-AWAITING_APPROVAL' : 'badge-SENT'}">
                      ${isAwaiting ? 'Draft - Awaiting Approval' : 'SENT (Simulated)'}
                    </span>
                    ${isAwaiting ? `<button class="btn-approve" onclick="approveTouch(${t.id}, false, this)">Approve &amp; Send</button>` : ''}
                    <a href="${tMailto}" class="btn-primary" style="height:28px; padding:0 10px; font-size:12px; text-decoration:none; display:inline-flex; align-items:center; gap:5px;" title="Send direct email to ${safeRecipient}">
                      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
                      <span>Direct email to ${safeRecipient}</span>
                    </a>
                    <a href="${tGmail}" target="_blank" class="btn-secondary" style="height:28px; padding:0 8px; font-size:12px; text-decoration:none; display:inline-flex; align-items:center; gap:4px;" title="Open compose in Gmail">
                      <span>Gmail</span>
                    </a>
                  </div>
                </div>

                <div class="email-header-table">
                  ${t.subject ? `<div><strong>Subject:</strong> <span>${escapeHtml(t.subject)}</span></div>` : ''}
                  <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:4px;">
                    <div><strong>To:</strong> ${escapeHtml(lead.name)} &lt;<span style="color:var(--accent); font-weight:500;">${safeRecipient}</span>&gt;</div>
                    <a href="${tMailto}" class="source-link" style="font-size:11.5px;">✉️ Compose in email app</a>
                  </div>
                </div>

                <div class="email-body-text">${escapeHtml(tBody)}</div>

                <div class="evidence-pill-box">
                  Grounded evidence: <strong>${escapeHtml(t.researched_evidence_used || 'Standard product messaging')}</strong>
                </div>

                <div style="margin-top:10px; padding:10px 12px; background:var(--surface-raised); border:1px solid var(--border-hairline); border-radius:var(--radius-md); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                  <div style="display:flex; align-items:center; gap:6px; font-size:12px;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
                    <span style="color:var(--text-secondary);">Direct dispatch: <strong style="color:var(--text-primary);">${safeRecipient}</strong></span>
                  </div>
                  <div style="display:flex; gap:6px; align-items:center;">
                    <a href="${tMailto}" class="btn-primary" style="height:26px; padding:0 10px; font-size:11px; text-decoration:none; display:inline-flex; align-items:center; gap:4px;">
                      <span>Send via Mail app</span>
                    </a>
                    <a href="${tGmail}" target="_blank" class="btn-secondary" style="height:26px; padding:0 8px; font-size:11px; text-decoration:none; display:inline-flex; align-items:center; gap:4px;">
                      <span>Open Gmail</span>
                    </a>
                    <button class="btn-secondary" onclick="copyEmailBody(${t.id})" style="height:26px; padding:0 8px; font-size:11px; cursor:pointer;">
                      <span>Copy body</span>
                    </button>
                  </div>
                </div>
              </div>
            `;
          });
        }
        document.getElementById('touches-body').innerHTML = tHtml;

        // Replies
        let rHtml = '';
        if (!replies.length) {
          rHtml = '<p style="color:var(--text-muted); font-size:12.5px;">No inbound replies received yet.</p>';
        } else {
          replies.forEach(r => {
            rHtml += `
              <div style="background:var(--surface-deep); border:1px solid var(--border-hairline); border-radius:var(--radius-md); padding:12px; margin-bottom:8px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                  <span style="font-weight:600; color:var(--text-primary); font-size:12.5px;">Reply to touch #${r.in_response_to_touch}</span>
                  <span class="badge badge-ESCALATED">${escapeHtml(r.classification)} (${Math.round((r.confidence || 0.85)*100)}%)</span>
                </div>
                <div style="font-style:italic; margin-bottom:6px; font-size:12.5px; color:var(--text-secondary);">"${escapeHtml(r.reply_text)}"</div>
                <div style="font-size:11.5px; color:var(--text-muted);">
                  Intent: <strong>${escapeHtml(r.extracted_intent || 'N/A')}</strong> | Sentiment: <span>${escapeHtml(r.sentiment || 'N/A')}</span>
                </div>
              </div>
            `;
          });
        }
        document.getElementById('replies-body').innerHTML = rHtml;
      } catch (err) {
        console.error('selectLead error:', err);
        showToast('Error loading lead details: ' + err.message);
      }
    }

    async function approveTouch(touchId, autoOpen = false, btnEl = null) {
      SoundFX.playClick();
      if (btnEl) { btnEl.disabled = true; btnEl.innerText = 'Approving...'; }
      try {
        const res = await fetch('/api/approve-touch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ touch_id: touchId })
        });
        const data = await res.json();
        if (!res.ok || data.status !== 'ok') {
          throw new Error(data.error || 'Could not approve touch');
        }
        SoundFX.playSuccess();
        const touchInfo = currentTouchesById[touchId] || {};
        const targetLeadId = (data.touch && data.touch.lead_id) ? data.touch.lead_id : activeLeadId;
        if (targetLeadId) activeLeadId = targetLeadId;

        showToast(touchInfo.to ? `Touch approved and marked sent for ${touchInfo.to}` : 'Touch approved and sent');

        await loadLeads();
        await loadHomeKpis();
        if (targetLeadId) {
          await selectLead(targetLeadId);
        }

        if (autoOpen && touchInfo.to) {
          const mailtoUrl = `mailto:${encodeURIComponent(touchInfo.to)}?subject=${encodeURIComponent(touchInfo.subject || '')}&body=${encodeURIComponent(touchInfo.content || '')}`;
          const a = document.createElement('a');
          a.href = mailtoUrl;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
        }
      } catch (err) {
        showToast('Error approving touch: ' + err.message);
        if (btnEl) { btnEl.disabled = false; btnEl.innerText = 'Approve & Send'; }
      }
    }

    function copyEmailBody(touchId) {
      const info = currentTouchesById[touchId];
      const text = info ? (info.content || '') : '';
      if (!text) {
        showToast('Nothing to copy');
        return;
      }
      copyToClipboard(text);
      showToast('Email body copied to clipboard');
    }

    async function loadLogs() {
      const res = await fetch('/api/logs');
      const logs = await res.json();
      const tbody = document.getElementById('logs-table-body');
      tbody.innerHTML = '';
      logs.forEach(l => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td style="color:var(--text-muted); font-family:var(--font-mono); font-size:11px;">${(l.timestamp || '').slice(0, 19).replace('T', ' ')}</td>
          <td><span style="font-family:var(--font-mono); font-size:11px;">${l.lead_id ? '#' + l.lead_id : '-'}</span></td>
          <td><span class="badge">${l.stage}</span></td>
          <td><strong style="color:var(--text-primary); font-size:12px;">${l.decision}</strong></td>
          <td class="reasoning-cell">${l.reasoning}</td>
        `;
        tbody.appendChild(tr);
      });
    }

    function sendQuickCommand(cmd) {
      document.getElementById('chat-input').value = cmd;
      sendChatMessage();
    }

    async function sendChatMessage() {
      const input = document.getElementById('chat-input');
      const text = input.value.trim();
      if (!text) return;

      SoundFX.playSend();
      const chatBox = document.getElementById('chat-messages');

      const userWrap = document.createElement('div');
      userWrap.className = 'message-wrapper user-wrap';
      userWrap.innerHTML = `
        <div class="msg-avatar">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path><circle cx="12" cy="7" r="4"></circle></svg>
        </div>
        <div class="message-bubble message user">${escapeHtml(text)}</div>
      `;
      chatBox.appendChild(userWrap);
      input.value = '';
      chatBox.scrollTop = chatBox.scrollHeight;

      const thinkingWrap = document.createElement('div');
      thinkingWrap.className = 'message-wrapper agent-wrap';
      thinkingWrap.id = 'temp-thinking';
      thinkingWrap.innerHTML = `
        <div class="msg-avatar">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
        </div>
        <div class="thinking-card">
          <div class="thinking-indicator-row">
            <div class="thinking-spinner"></div>
            <span id="thinking-step-label">Researching web context...</span>
          </div>
          <div class="thinking-steps-progress">
            <span class="thinking-step-pill active" id="th-step-1">1. DDG RAG</span>
            <span class="thinking-step-pill" id="th-step-2">2. Relevancy</span>
            <span class="thinking-step-pill" id="th-step-3">3. Verification</span>
          </div>
        </div>
      `;
      chatBox.appendChild(thinkingWrap);
      chatBox.scrollTop = chatBox.scrollHeight;

      setTimeout(() => {
        const s2 = document.getElementById('th-step-2');
        const lbl = document.getElementById('thinking-step-label');
        if (s2 && lbl) {
          s2.classList.add('active');
          lbl.innerText = 'Extracting factual evidence...';
        }
      }, 900);

      try {
        const res = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: text })
        });
        const data = await res.json();
        thinkingWrap.remove();
        if (!res.ok || data.status === 'error') {
          throw new Error(data.error || `HTTP ${res.status}`);
        }

        if (data.lead_id) {
          activeLeadId = data.lead_id;
          loadLeads();
        }
        if (data.discovery_data && data.discovery_data.company_name) {
          chatDiscoveryByCompany[data.discovery_data.company_name.toLowerCase()] = data.discovery_data;
        }

        SoundFX.playReceive();

        const agentWrap = document.createElement('div');
        agentWrap.className = 'message-wrapper agent-wrap';
        agentWrap.innerHTML = `
          <div class="msg-avatar">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
          </div>
          <div class="message-bubble message agent">
            <div class="message-header-meta">
              <span class="message-sender-name">Outreach Agent</span>
              <span class="message-grounding-tag">DuckDuckGo RAG</span>
              <span style="margin-left:auto;">${new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}</span>
            </div>
            <div class="agent-reply-body">${data.reply}</div>
            <div class="message-actions-bar">
              <button class="btn-msg-copy" onclick="copyMessageText(this)">
                <span>Copy</span>
              </button>
            </div>
          </div>
        `;
        chatBox.appendChild(agentWrap);
        chatBox.scrollTop = chatBox.scrollHeight;
      } catch (err) {
        thinkingWrap.innerHTML = `<div class="message-bubble message agent"><span style="color:var(--semantic-negative);">Error: ${escapeHtml(err.message)}</span></div>`;
      }
    }

    async function launchProspectFromChat(btnOrName, companyArg, roleArg, sourceUrlArg) {
      let name, company, role, sourceUrl, btnEl = null;
      if (btnOrName && typeof btnOrName === 'object' && btnOrName.getAttribute) {
        btnEl = btnOrName;
        try {
          const payload = JSON.parse(btnEl.getAttribute('data-prospect') || '{}');
          name = payload.name || '';
          company = payload.company || '';
          role = payload.designation || payload.role || '';
          sourceUrl = payload.source_url || '';
        } catch (e) {
          return;
        }
      } else {
        name = btnOrName;
        company = companyArg;
        role = roleArg;
        sourceUrl = sourceUrlArg;
      }
      if (!name || !company) return;
      if (btnEl) { btnEl.disabled = true; btnEl.innerText = 'Researching...'; }

      SoundFX.playSend();
      const chatBox = document.getElementById('chat-messages');
      const notifyWrap = document.createElement('div');
      notifyWrap.className = 'message-wrapper agent-wrap';
      notifyWrap.innerHTML = `
        <div class="msg-avatar">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
        </div>
        <div class="message-bubble message agent">
          <strong>Initiating research for ${escapeHtml(name)} (${escapeHtml(role)}) at ${escapeHtml(company)}...</strong><br>
          DuckDuckGo search and RAG scoring in progress. Touch #1 will be held in <em>Draft - Awaiting Approval</em>.
        </div>
      `;
      chatBox.appendChild(notifyWrap);
      chatBox.scrollTop = chatBox.scrollHeight;

      try {
        const cachedContext = chatDiscoveryByCompany[company.toLowerCase()] || null;
        const res = await fetch('/api/launch-prospect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name,
            company,
            designation: role,
            source_url: sourceUrl,
            context_dossier: cachedContext
          })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error' || !data.lead_id) {
          throw new Error(data.error || 'Could not initiate prospect research');
        }
        activeLeadId = data.lead_id;
        SoundFX.playSuccess();
        const pEmail = name.toLowerCase().replace(/[^a-z0-9]+/g, '.') + '@' + company.toLowerCase().replace(/[^a-z0-9]+/g, '') + '.com';
        const encToChat = encodeURIComponent(pEmail);
        const encSubChat = encodeURIComponent(data.first_touch.subject || ('Thought regarding ' + company));
        const encBodyChat = encodeURIComponent(data.first_touch.content || '');
        const mailtoChat = `mailto:${encToChat}?subject=${encSubChat}&body=${encBodyChat}`;
        const gmailChat = `https://mail.google.com/mail/?view=cm&fs=1&to=${encToChat}&su=${encSubChat}&body=${encBodyChat}`;

        notifyWrap.querySelector('.message-bubble').innerHTML = `
          <strong>Outreach initiated for ${escapeHtml(name)} at ${escapeHtml(company)} (Lead #${Number(data.lead_id)})</strong><br><br>
          <strong>Touch #1 Drafted (Status: Draft - Awaiting Approval):</strong><br>
          <em>To:</em> <strong style="color:var(--text-primary);">${escapeHtml(pEmail)}</strong><br>
          <em>Subject:</em> ${escapeHtml(data.first_touch.subject || '')}<br>
          <pre style="background:var(--surface-deep); border:1px solid var(--border-hairline); color:var(--text-primary); padding:12px; border-radius:6px; margin:8px 0; white-space:pre-wrap;">${escapeHtml(data.first_touch.content || '')}</pre>
          <small style="color:var(--text-muted);">Source evidence: ${escapeHtml(data.first_touch.researched_evidence_used || sourceUrl)}</small><br><br>
          <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
            <a href="${mailtoChat}" class="btn-primary" style="font-size:12px; height:28px; padding:0 12px; text-decoration:none; display:inline-flex; align-items:center; gap:5px;">✉️ Direct email to ${escapeHtml(pEmail)}</a>
            <a href="${gmailChat}" target="_blank" class="btn-secondary" style="font-size:12px; height:28px; padding:0 10px; text-decoration:none; display:inline-flex; align-items:center; gap:4px;">Open Gmail</a>
            <button onclick="selectLead(${Number(data.lead_id)});" class="btn-secondary" style="font-size:12px; height:28px; padding:0 10px; cursor:pointer;">Review in sequence viewer</button>
          </div>
        `;
        if (btnEl) btnEl.innerText = `✓ Lead #${data.lead_id} Drafted`;
        chatBox.scrollTop = chatBox.scrollHeight;
        await loadLeads();
      } catch (err) {
        notifyWrap.querySelector('.message-bubble').innerHTML = `<span style="color:var(--semantic-negative);">Error: ${escapeHtml(err.message)}</span>`;
        if (btnEl) { btnEl.disabled = false; btnEl.innerText = `⚡ Research ${name}`; }
      }
    }

    function copyMessageText(btn) {
      const bubble = btn.closest('.message-bubble');
      if (!bubble) return;
      const bodyNode = bubble.querySelector('.agent-reply-body');
      const text = bodyNode ? bodyNode.innerText.trim() : bubble.innerText.replace('Copy', '').trim();
      copyToClipboard(text);
      const span = btn.querySelector('span') || btn;
      span.innerText = 'Copied';
      showToast('Copied to clipboard');
      setTimeout(() => { span.innerText = 'Copy'; }, 1800);
    }

    function openAddLeadModal() {
      SoundFX.playClick();
      document.getElementById('lead-name').value = '';
      document.getElementById('lead-company').value = '';
      document.getElementById('lead-role').value = '';
      document.getElementById('lead-industry').value = '';
      document.getElementById('add-lead-modal').classList.add('open');
      setTimeout(() => document.getElementById('lead-name').focus(), 40);
    }
    function closeAddLeadModal() {
      document.getElementById('add-lead-modal').classList.remove('open');
    }

    async function submitNewLead() {
      const name = document.getElementById('lead-name').value.trim();
      const company = document.getElementById('lead-company').value.trim();
      const role = document.getElementById('lead-role').value.trim();
      const industry = document.getElementById('lead-industry').value.trim();
      if (!name || !company) { showToast('Name and Company are required'); return; }

      closeAddLeadModal();
      switchTab('chat');
      SoundFX.playSend();

      const chatBox = document.getElementById('chat-messages');
      const notifyWrap = document.createElement('div');
      notifyWrap.className = 'message-wrapper agent-wrap';
      notifyWrap.innerHTML = `
        <div class="msg-avatar">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
        </div>
        <div class="message-bubble message agent">
          <strong>Researching ${escapeHtml(name)} at ${escapeHtml(company)}...</strong><br>
          DuckDuckGo search and RAG scoring in progress. Touch #1 will be held in <em>Draft - Awaiting Approval</em>.
        </div>
      `;
      chatBox.appendChild(notifyWrap);
      chatBox.scrollTop = chatBox.scrollHeight;

      try {
        const res = await fetch('/api/leads', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, company, role, industry })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error' || !data.lead_id) {
          throw new Error(data.error || 'Could not create lead');
        }
        activeLeadId = data.lead_id;
        SoundFX.playSuccess();

        notifyWrap.querySelector('.message-bubble').innerHTML = `
          <strong>Lead #${Number(data.lead_id)} (${escapeHtml(name)}) ready</strong><br><br>
          <strong>Touch #1 Drafted (Status: Draft - Awaiting Approval):</strong><br>
          <em>Subject:</em> ${escapeHtml(data.first_touch.subject || 'Direct note')}<br>
          <pre style="background:var(--surface-deep); border:1px solid var(--border-hairline); padding:12px; border-radius:6px; margin:8px 0; white-space:pre-wrap;">${escapeHtml(data.first_touch.content || '')}</pre>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button class="btn-approve" onclick="approveTouch(${Number(data.first_touch.touch_id)}, false, this)">Approve &amp; Send</button>
            <button class="btn-secondary" onclick="selectLead(${Number(data.lead_id)})" style="height:32px; font-size:12px;">Review in sequence viewer</button>
          </div>
        `;
        chatBox.scrollTop = chatBox.scrollHeight;
        await loadLeads();
      } catch (err) {
        notifyWrap.querySelector('.message-bubble').innerHTML = `<span style="color:var(--semantic-negative);">Error adding lead: ${escapeHtml(err.message)}</span>`;
      }
    }

    function openSimulateReplyModal() {
      if (!activeLeadId) { showToast('Select a lead first'); return; }
      SoundFX.playClick();
      document.getElementById('simulate-custom-reply').value = '';
      document.getElementById('simulate-reply-modal').classList.add('open');
    }
    function closeSimulateReplyModal() {
      document.getElementById('simulate-reply-modal').classList.remove('open');
    }
    function applySimulatePreset(text) {
      document.getElementById('simulate-custom-reply').value = text;
    }
    async function submitSimulateReply() {
      const text = document.getElementById('simulate-custom-reply').value.trim();
      if (!text) { showToast('Please enter or select a reply text'); return; }
      closeSimulateReplyModal();
      SoundFX.playSend();

      try {
        const res = await fetch('/api/reply', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lead_id: activeLeadId, reply_text: text })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error') {
          throw new Error(data.error || 'Failed to classify reply');
        }
        SoundFX.playSuccess();
        showToast(`Decision: ${data.decision.decision} (Status: ${data.decision.status})`);
        await loadLeads();
        await selectLead(activeLeadId);
      } catch (err) {
        showToast('Error processing reply: ' + err.message);
      }
    }

    function openSimulateAdvanceModal() {
      if (!activeLeadId) { showToast('Select a lead first'); return; }
      SoundFX.playClick();
      document.getElementById('simulate-advance-modal').classList.add('open');
    }
    function closeSimulateAdvanceModal() {
      document.getElementById('simulate-advance-modal').classList.remove('open');
    }
    async function confirmCadenceAdvance() {
      closeSimulateAdvanceModal();
      SoundFX.playSend();
      try {
        const res = await fetch('/api/advance', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lead_id: activeLeadId })
        });
        const data = await res.json();
        if (!res.ok || data.status === 'error') {
          throw new Error(data.error || 'Failed to advance cadence');
        }
        SoundFX.playSuccess();
        if (data.decision && data.decision.decision === 'TOUCH_PENDING_APPROVAL') {
          showToast('Approve pending draft touch before advancing cadence');
        } else if (data.decision && data.decision.decision === 'SEQUENCE_CLOSED') {
          showToast(`Sequence already ${data.decision.status}`);
        } else {
          showToast(`Cadence advanced: ${data.decision.decision}`);
        }
        await loadLeads();
        await selectLead(activeLeadId);
      } catch (err) {
        showToast('Error advancing cadence: ' + err.message);
      }
    }

    // Spotlight Command Palette
    const SPOTLIGHT_COMMANDS = [
      { label: 'Overview', badge: 'Tab', action: () => switchTab('home') },
      { label: 'Chat', badge: 'Tab', action: () => switchTab('chat') },
      { label: 'Company discovery', badge: 'Tab', action: () => switchTab('discovery') },
      { label: 'Leads and pipeline', badge: 'Tab', action: () => switchTab('leads') },
      { label: 'RAG sequence', badge: 'Tab', action: () => switchTab('detail') },
      { label: 'Email analytics', badge: 'Tab', action: () => switchTab('analytics') },
      { label: 'Product settings', badge: 'Tab', action: () => switchTab('settings') },
      { label: 'Decision logs', badge: 'Tab', action: () => switchTab('logs') },
      { label: 'Find matching companies', badge: 'Feature Fit', action: () => triggerMarketMatch() },
      { label: 'Research NVIDIA', badge: 'Discovery', action: () => { switchTab('discovery'); setDiscoveryInput('NVIDIA'); } },
      { label: 'Research Google', badge: 'Discovery', action: () => { switchTab('discovery'); setDiscoveryInput('Google'); } },
      { label: 'Research Microsoft', badge: 'Discovery', action: () => { switchTab('discovery'); setDiscoveryInput('Microsoft'); } },
      { label: 'Research Infosys', badge: 'Discovery', action: () => { switchTab('discovery'); setDiscoveryInput('Infosys'); } },
      { label: 'Use demo lead (Founder)', badge: 'Demo', action: () => loadDemoLead('founder') },
      { label: 'Use demo lead (HR)', badge: 'Demo', action: () => loadDemoLead('hr') },
      { label: 'Use demo lead (CTO)', badge: 'Demo', action: () => loadDemoLead('cto') },
      { label: 'Add new lead', badge: 'Action', action: () => openAddLeadModal() },
      { label: 'Toggle audio feedback', badge: 'Audio', action: () => SoundFX.toggle() }
    ];

    function openSpotlightModal() {
      SoundFX.playClick();
      const modal = document.getElementById('spotlight-modal');
      modal.classList.add('open');
      const input = document.getElementById('spotlight-input');
      input.value = '';
      filterSpotlightList('');
      setTimeout(() => input.focus(), 40);
    }

    function closeSpotlightModal() {
      document.getElementById('spotlight-modal').classList.remove('open');
    }

    function filterSpotlightList(query) {
      const q = query.toLowerCase().trim();
      const list = document.getElementById('spotlight-list');
      list.innerHTML = '';
      const filtered = SPOTLIGHT_COMMANDS.filter(c => !q || c.label.toLowerCase().includes(q) || c.badge.toLowerCase().includes(q));
      filtered.forEach((c, idx) => {
        const item = document.createElement('div');
        item.className = 'spotlight-item' + (idx === 0 ? ' highlighted' : '');
        item.innerHTML = `<span>${escapeHtml(c.label)}</span><span class="spotlight-badge">${escapeHtml(c.badge)}</span>`;
        item.onmouseenter = () => {
          list.querySelectorAll('.spotlight-item').forEach(el => el.classList.remove('highlighted'));
          item.classList.add('highlighted');
        };
        item.onclick = () => {
          closeSpotlightModal();
          c.action();
        };
        list.appendChild(item);
      });
    }

    function handleSpotlightKey(e) {
      const items = Array.from(document.querySelectorAll('#spotlight-list .spotlight-item'));
      let idx = items.findIndex(el => el.classList.contains('highlighted'));
      if (e.key === 'Escape') { closeSpotlightModal(); return; }
      if (e.key === 'ArrowDown' && items.length) {
        e.preventDefault();
        if (idx >= 0) items[idx].classList.remove('highlighted');
        items[(idx + 1) % items.length].classList.add('highlighted');
      } else if (e.key === 'ArrowUp' && items.length) {
        e.preventDefault();
        if (idx >= 0) items[idx].classList.remove('highlighted');
        items[(idx - 1 + items.length) % items.length].classList.add('highlighted');
      } else if (e.key === 'Enter') {
        const highlighted = document.querySelector('.spotlight-item.highlighted');
        if (highlighted) highlighted.click();
      }
    }

    window.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        openSpotlightModal();
      } else if (e.key === 'Escape') {
        closeSpotlightModal();
        closeAddLeadModal();
        closeSimulateReplyModal();
        closeSimulateAdvanceModal();
        closeDemoDropdown();
      }
    });

    // Initialize
    SoundFX.updateUI();
    checkHealth();
    loadLeads();
    loadSettings();
    loadHomeKpis();
    resumeCarousel();
  </script>
</body>
</html>"""

class AgentWebHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Quiet console logger

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode("utf-8"))
            return

        try:
            if path == "/api/status":
                info = ollama.get_provider_info()
                data = {
                    "ollama_connected": info["connected"],
                    "provider": info["provider"],
                    "ollama_model": info["model"],
                    "ollama_base_url": ollama.base_url
                }
                self.send_json(data)
                return

            elif path == "/api/settings":
                settings = db.get_product_settings()
                nv_key = settings.pop("nvidia_api_key", "")
                gm_key = settings.pop("gemini_api_key", "")
                settings["has_nvidia_key"] = bool(nv_key or ollama.nvidia_api_key)
                settings["has_gemini_key"] = bool(gm_key or ollama.gemini_api_key)
                raw_feats = settings.get("product_features")
                if isinstance(raw_feats, str):
                    try:
                        settings["product_features"] = json.loads(raw_feats)
                    except Exception:
                        settings["product_features"] = []
                self.send_json(settings)
                return

            elif path == "/api/leads":
                leads = db.list_leads()
                self.send_json(leads)
                return

            elif path == "/api/lead":
                query = urllib.parse.parse_qs(parsed.query)
                raw_id = query.get("id", ["0"])[0]
                if not str(raw_id).isdigit():
                    self.send_json({"status": "error", "error": "Invalid lead id"}, status=400)
                    return
                lead_id = int(raw_id)
                lead = db.get_lead(lead_id)
                touches = db.get_touches_for_lead(lead_id)
                replies = db.get_replies_for_lead(lead_id)
                self.send_json({"lead": lead, "touches": touches, "replies": replies})
                return

            elif path == "/api/logs":
                logs = db.get_decision_logs()
                self.send_json(logs)
                return

            elif path == "/api/kpis":
                leads = db.list_leads()
                count = len(leads) if isinstance(leads, list) else 0
                all_touches = []
                all_replies = []
                stream_rows = []
                for l in leads:
                    l_touches = db.get_touches_for_lead(l["id"])
                    l_replies = db.get_replies_for_lead(l["id"])
                    all_touches.extend(l_touches)
                    all_replies.extend(l_replies)
                    if len(stream_rows) < 12:
                        dossier = l.get("research_dossier") or {}
                        ff = dossier.get("feature_fit") if isinstance(dossier, dict) else {}
                        ff = ff if isinstance(ff, dict) else {}
                        feature_name = ff.get("feature") or ff.get("name") or "DuckDuckGo RAG Recon"
                        fit_pct = f"{ff.get('fit_score', 90)}%"
                        latest_touch = l_touches[-1] if l_touches else None
                        touch_status = latest_touch.get("status", "NONE") if latest_touch else "NONE"
                        latest_reply = l_replies[-1] if l_replies else None
                        reply_class = latest_reply.get("classification", "") if latest_reply else ""
                        stream_rows.append({
                            "lead_id": l["id"],
                            "name": l.get("name", ""),
                            "role": l.get("role", ""),
                            "company": l.get("company", ""),
                            "feature": feature_name,
                            "fit": fit_pct,
                            "cadence": f"Touch #{max(l.get('current_touch', 0), len(l_touches))} / 4",
                            "touch_status": touch_status,
                            "lead_status": l.get("status", "NEW"),
                            "reply_status": reply_class or ("PENDING_REPLY" if touch_status == "SENT" else "DRAFT_HOLD")
                        })

                sent_touches = [t for t in all_touches if t.get("status") == "SENT"]
                awaiting_touches = [t for t in all_touches if t.get("status") == "AWAITING_APPROVAL"]
                escalated_leads = [l for l in leads if l.get("status") in ["ESCALATED", "WON"]]
                sent_count = len(sent_touches)
                reply_count = len(all_replies)
                reply_rate = f"{round((reply_count / sent_count) * 100, 1)}%" if sent_count > 0 else "0.0%"
                conversion_rate = f"{round((len(escalated_leads) / count) * 100, 1)}%" if count > 0 else "0.0%"

                kpi_data = {
                    "total_leads": count,
                    "total_touches": len(all_touches),
                    "sent_count": sent_count,
                    "awaiting_count": len(awaiting_touches),
                    "reply_count": reply_count,
                    "escalated_count": len(escalated_leads),
                    "reply_rate": reply_rate,
                    "conversion_rate": conversion_rate,
                    "stream_rows": stream_rows,
                    "lead_count": count
                }
                self.send_json(kpi_data)
                return
        except Exception as e:
            self.send_json({"status": "error", "error": str(e)}, status=500)
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            payload = {}

        try:
            if path == "/api/settings":
                db.save_product_settings(payload)
                ollama.configure_keys(
                    nvidia_api_key=payload.get("nvidia_api_key") if payload.get("nvidia_api_key") else None,
                    gemini_api_key=payload.get("gemini_api_key") if payload.get("gemini_api_key") else None
                )
                self.send_json({"status": "ok"})
                return

            elif path == "/api/match-product":
                category = payload.get("category", "all")
                custom_company = payload.get("custom_company", "").strip()
                matched = orchestrator.match_companies_for_product(
                    category=category,
                    custom_companies=[custom_company] if custom_company else None
                )
                res_obj: Dict[str, Any] = {"status": "ok", "matches": matched}
                if not matched:
                    res_obj["warning"] = (
                        "Could not verify live matching buyer companies for your current product entry. "
                        "Ensure internet access is available or add an NVIDIA NIM / Gemini API key in Product Settings for rapid market synthesis."
                    )
                self.send_json(res_obj)
                return

            elif path == "/api/discover":
                company = payload.get("company", "").strip()
                if not company:
                    self.send_json({"status": "error", "error": "Company name is required"}, status=400)
                    return
                mode = payload.get("mode", "live")
                discovery_res = orchestrator.discover_company(company, mode=mode)
                self.send_json(discovery_res)
                return

            elif path == "/api/launch-prospect":
                company = payload.get("company", "").strip()
                name = payload.get("name", "").strip()
                designation = payload.get("designation", "").strip()
                if not company or not name:
                    self.send_json({"status": "error", "error": "Company and name are required"}, status=400)
                    return
                context = payload.get("context_dossier")
                result = orchestrator.select_and_launch_prospect(
                    company=company,
                    prospect_name=name,
                    designation=designation,
                    context_dossier=context
                )
                self.send_json(result)
                return

            elif path == "/api/demo-lead":
                demo_type = payload.get("type", "founder")
                res = orchestrator.load_demo_lead(demo_type)
                self.send_json(res)
                return

            elif path == "/api/approve-touch":
                touch_id = int(payload.get("touch_id", 0))
                if touch_id <= 0:
                    self.send_json({"status": "error", "error": "Invalid touch_id"}, status=400)
                    return
                approved_touch = orchestrator.approve_and_send(touch_id)
                self.send_json({"status": "ok", "touch": approved_touch})
                return

            elif path == "/api/leads":
                name = payload.get("name", "").strip()
                company = payload.get("company", "").strip()
                role = payload.get("role", "").strip()
                industry = payload.get("industry", "").strip()
                if not name or not company:
                    self.send_json({"status": "error", "error": "Name and company are required"}, status=400)
                    return
                email = payload.get("email") or f"{name.lower().replace(' ', '.')}@{company.lower().replace(' ', '')}.com"

                result = orchestrator.onboard_and_launch_lead(
                    name=name,
                    company=company,
                    role=role,
                    email=email,
                    industry=industry
                )
                self.send_json(result)
                return

            elif path == "/api/reply":
                lead_id = int(payload.get("lead_id", 0))
                reply_text = payload.get("reply_text", "").strip()
                if lead_id <= 0 or not reply_text:
                    self.send_json({"status": "error", "error": "Valid lead_id and reply_text are required"}, status=400)
                    return
                result = orchestrator.handle_inbound_reply(lead_id, reply_text)
                self.send_json(result)
                return

            elif path == "/api/advance":
                lead_id = int(payload.get("lead_id", 0))
                if lead_id <= 0:
                    self.send_json({"status": "error", "error": "Valid lead_id is required"}, status=400)
                    return
                result = orchestrator.advance_cadence_no_reply(lead_id)
                self.send_json(result)
                return

            elif path == "/api/chat":
                msg = payload.get("message", "").strip()
                parsed = parse_user_command(msg)

                # Command 1: Specific named lead: "Research [Name] at [Company], [Role]"
                if parsed["type"] == "named_lead":
                    p_name = parsed["name"]
                    p_comp = parsed["company"]
                    p_role = parsed["role"]
                    res = orchestrator.onboard_and_launch_lead(
                        name=p_name,
                        company=p_comp,
                        role=p_role,
                        industry="Technology"
                    )
                    p_email = f"{p_name.lower().replace(' ', '.')}@{p_comp.lower().replace(' ', '')}.com"
                    t_subj = res['first_touch'].get('subject', '')
                    t_body = res['first_touch'].get('content', '')
                    t_evid = res['first_touch'].get('researched_evidence_used', '')
                    mailto_chat = f"mailto:{p_email}?subject={urllib.parse.quote(t_subj)}&body={urllib.parse.quote(t_body)}"
                    gmail_chat = f"https://mail.google.com/mail/?view=cm&fs=1&to={p_email}&su={urllib.parse.quote(t_subj)}&body={urllib.parse.quote(t_body)}"

                    reply_text = (
                        f"✅ <strong>Researched {html.escape(p_name)} at {html.escape(p_comp)} (Lead #{res['lead_id']})</strong><br><br>"
                        f"<strong>Touch #1 Drafted (Status: Draft - Awaiting Approval):</strong><br>"
                        f"<em>To:</em> <span style='color:var(--accent); font-weight:500;'>{html.escape(p_email)}</span><br>"
                        f"<em>Subject:</em> {html.escape(t_subj)}<br>"
                        f"<pre style='background:#f5f0e0; border:1px solid #e5e5e5; color:#0a0a0a; padding:12px; border-radius:12px; margin:8px 0; white-space:pre-wrap;'>{html.escape(t_body)}</pre>"
                        f"<small style='color:var(--text-muted);'>Evidence: {html.escape(t_evid)}</small><br><br>"
                        f"<div style='display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap;'>"
                        f"<a href='{html.escape(mailto_chat, quote=True)}' class='btn-primary' style='font-size:12px; height:28px; padding:0 12px; text-decoration:none; display:inline-flex; align-items:center; gap:5px;'>✉️ Direct email to {html.escape(p_email)}</a>"
                        f"<a href='{html.escape(gmail_chat, quote=True)}' target='_blank' class='btn-secondary' style='font-size:12px; height:28px; padding:0 10px; text-decoration:none; display:inline-flex; align-items:center; gap:4px;'>Open Gmail</a>"
                        f"<button onclick=\"selectLead({res['lead_id']})\" class='btn-secondary' style='font-size:12px; height:28px; padding:0 12px; cursor:pointer;'>👉 Review in 'RAG Dossier &amp; Sequence' Tab</button>"
                        f"</div>"
                        f"👉 <em>Go to 'RAG Dossier &amp; Sequence' tab to review and click 'Approve &amp; Send'.</em>"
                    )
                    self.send_json({"reply": reply_text, "lead_id": res["lead_id"]})
                    return

                # Command 2: Company-only search: "Research [Company]" (e.g. "Research NVIDIA", "Research Google")
                elif parsed["type"] == "company_discovery":
                    company_target = parsed["company"]
                    mode = parsed.get("mode", "live")
                    disc = orchestrator.discover_company(company_target, mode=mode)

                    # Company discovery response
                    if disc.get("status") == "SEARCH_FAILED":
                        reply_text = (
                            f"🏢 <strong>Company Discovery: {html.escape(company_target)}</strong><br><br>"
                            f"<div style='background:#f5f0e0; border:1px solid #e5e5e5; color:#0a0a0a; padding:16px; border-radius:16px; margin:8px 0;'>"
                            f"<strong>Search Status: Connection Timed Out</strong><br>"
                            f"{html.escape(disc.get('search_error') or 'DuckDuckGo search connection timed out.')}<br><br>"
                            f"<div style='background:#ffffff; border:1px solid #e5e5e5; padding:10px; border-radius:12px; font-size:12px; color:var(--text-secondary);'>"
                            f"🛡️ <strong>Anti-Hallucination Policy:</strong> Zero artificial or unverified employee names were generated."
                            f"</div>"
                            f"</div>"
                        )
                    elif disc.get("status") == "NOT_FOUND" or not disc.get("prospects"):
                        overview_html = ""
                        if disc.get("company_overview") and disc.get("company_overview") not in ["NOT FOUND", "Search Failed"]:
                            overview_html = f"<p>{html.escape(disc.get('company_overview'))}</p><br>"
                        reply_text = (
                            f"🏢 <strong>Company Discovery: {html.escape(company_target)}</strong><br><br>"
                            f"{overview_html}"
                            f"<strong>Status: NOT FOUND</strong><br>"
                            f"<p style='color:var(--text-muted);'>{html.escape(disc.get('search_warning') or 'Search returned 0 verified leadership results for this company. Zero employee names were invented.')}</p>"
                        )
                    else:
                        if disc.get("data_source") == "LIVE_SEARCH":
                            header_badge = "<span class='badge' style='background:#0a0a0a; color:#ffffff; font-weight:700;'>LIVE SEARCH • VERIFIED RESEARCH</span>"
                        elif disc.get("is_demo_mode") or disc.get("data_source") in ["DEMO_DATA", "DEMO_MODE"]:
                            header_badge = "<span class='badge' style='background:#f5f0e0; color:#0a0a0a; border:1px solid #e5e5e5;'>DEMO MODE • VERIFIED RESEARCH</span>"
                        else:
                            header_badge = "<span class='badge' style='background:#0a0a0a; color:#ffffff; font-weight:700;'>VERIFIED RESEARCH</span>"

                        reply_text = (
                            f"🏢 <strong>Company Discovery: {html.escape(disc['company_name'])}</strong> {header_badge}<br><br>"
                            f"<p>{html.escape(disc.get('company_overview', ''))}</p><br>"
                            f"<strong>Discovered Public Decision-Makers:</strong><br>"
                        )
                        for idx, p in enumerate(disc.get("prospects", [])):
                            btn_payload = html.escape(json.dumps({
                                "name": p.get("name", ""),
                                "company": disc.get("company_name", company_target),
                                "designation": p.get("designation", ""),
                                "source_url": p.get("source_url", "")
                            }), quote=True)

                            v_status = p.get("verification_status", "UNVERIFIED")
                            p_desig = p.get("designation", "")
                            if v_status == "ROLE_NOT_VERIFIED" or p_desig == "Role not verified":
                                role_html = "<span style='color:var(--text-muted); font-weight:600;'>Role not verified</span> <span class='badge' style='background:#f5f0e0; color:var(--text-secondary); border:1px solid #e5e5e5; font-size:10px;'>ROLE NOT VERIFIED</span>"
                            elif v_status == "CONFLICTING_SOURCES" or "Conflicting sources" in p_desig:
                                role_html = "<span style='color:var(--text-primary); font-weight:600;'>Conflicting sources – manual verification required</span> <span class='badge' style='background:#ffb084; color:#0a0a0a; border:1px solid rgba(10,10,10,0.12); font-size:10px;'>CONFLICTING SOURCES</span>"
                            else:
                                role_html = f"<span style='color:var(--text-primary); font-weight:600;'>{html.escape(p_desig)}</span> <span class='badge' style='background:#0a0a0a; color:#ffffff; font-weight:700; font-size:10px;'>VERIFIED</span>"

                            src_url = p.get('source_url', '#')
                            src_title = p.get('source_title', src_url or 'Verified Source')
                            reply_text += (
                                f"<div style='background:#ffffff; border:1px solid #e5e5e5; padding:16px; border-radius:16px; margin:10px 0; box-shadow:0 1px 4px rgba(10,10,10,0.03);'>"
                                f"<strong style='color:#0a0a0a; font-size:15px;'>{html.escape(p['name'])}</strong> — {role_html}<br>"
                                f"<small style='color:var(--text-secondary);'>{html.escape(p.get('professional_relevance', ''))}</small><br>"
                                f"<a href='{html.escape(src_url, quote=True)}' target='_blank' style='color:#0a0a0a; text-decoration:underline; font-weight:500; font-size:12px;'>🔗 Source: {html.escape(src_title)}</a><br>"
                                f"<small style='color:var(--text-muted);'>🕒 Retrieved: {html.escape(p.get('retrieval_timestamp', disc.get('retrieval_timestamp', 'N/A')))} | Status: {html.escape(p.get('search_status', disc.get('search_status', 'SUCCESS')))}</small><br>"
                                f"<button data-prospect=\"{btn_payload}\" onclick=\"launchProspectFromChat(this)\" class='btn-action-sm' style='margin-top:10px;'>⚡ Research {html.escape(p['name'])}</button>"
                                f"</div>"
                            )

                    self.send_json({"reply": reply_text, "discovery_data": disc})
                    return

                # Default: Conversational response
                try:
                    reply = ollama.generate(
                        prompt=msg,
                        system_prompt=(
                            "You are an AI sales outreach strategist and autonomous sales agent assistant. "
                            "Assist the user with prospecting strategy, review drafts, or explain your decision-making framework."
                        )
                    )
                except Exception:
                    reply = (
                        "I'm ready to assist! Here are the supported commands:<br>"
                        "• <code>Research NVIDIA</code> (or <code>Research Google</code>) — Discover company overview &amp; verified leadership<br>"
                        "• <code>Research Satya Nadella at Microsoft, CEO</code> — Direct prospect research &amp; sequence drafting<br>"
                        "• Or click <strong>⚡ Demo lead</strong> in the top header for instant 1-click testing!"
                    )

                self.send_json({"reply": reply})
                return
        except Exception as e:
            self.send_json({"status": "error", "error": str(e)}, status=500)
            return

        self.send_error(404)

    def send_json(self, data: Any, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def start_server(port: int = 8000):
    actual_port = int(os.getenv("PORT", port))
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    server = socketserver.ThreadingTCPServer(("0.0.0.0", actual_port), AgentWebHandler)
    print(f"🚀 Sales Outreach Agent Web UI running at http://localhost:{actual_port}")
    server.serve_forever()

if __name__ == "__main__":
    start_server(8000)
