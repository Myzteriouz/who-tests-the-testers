"""Who Tests the Testers — your tests are green, but are they catching bugs?"""
from .checklist import render_checklist
from .dashboard import DashboardError, load_history, render_dashboard
from .doctor import Check, render_doctor, run_doctor
from .config import Config, ConfigError, load_config
from .diff import DiffError, changed_test_files
from .flake import analyse_flake, analyse_flake_file
from .heal_audit import (HealError, HealRecord, audit_from_dicts,
                         audit_heals, classify_heal, load_heals_file)
from .history import record_history
from .judge_eval import evaluate_judge
from .judge_kit import JudgeKitError, generate_judge_kit
from .mutation import MutationError, analyse_mutation_file
from .oracle import OracleReport, score_file, score_oracle
from .report import (render_html, render_json, render_md,
                     render_pr_comment, render_sarif)
from .scanner import (ScanResult, band_for, build_helper_index,
                      build_helper_index_full, build_step_index,
                      framework_for, scan_brace, scan_feature, scan_path)
from .trust_routing import route_many, route_test
from .tsconfig import TsConfig, find_tsconfig, parse_jsonc
from .version import __version__
__all__ = [
    "Check", "Config", "ConfigError", "DashboardError", "DiffError",
    "HealError", "HealRecord", "JudgeKitError", "MutationError",
    "OracleReport",
    "ScanResult", "TsConfig",
    "analyse_flake", "analyse_flake_file", "analyse_mutation_file",
    "audit_from_dicts",
    "audit_heals", "band_for", "build_helper_index",
    "build_helper_index_full", "build_step_index",
    "changed_test_files", "classify_heal",
    "evaluate_judge", "find_tsconfig", "framework_for",
    "generate_judge_kit", "load_config", "load_heals_file",
    "load_history", "parse_jsonc", "record_history",
    "render_checklist", "render_dashboard", "render_doctor",
    "render_html", "render_json", "render_md", "render_pr_comment",
    "render_sarif", "run_doctor",
    "route_many", "route_test", "scan_brace", "scan_feature",
    "scan_path", "score_file",
    "score_oracle", "__version__",
]
