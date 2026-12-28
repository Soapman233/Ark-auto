"""Offline multiplayer checks. Run from the repository root with Python 3.12."""
import os
from pathlib import Path
import sys
import unittest


# Select the data-only cases explicitly. The other tests in these same
# modules load recorded matches, media, native libraries or engine catalogs.
SUITES = {
    "alpha": ["Selection"],
    "move_integrity": ["MoveIntegrity"],
    "drag_geometry": ["DragGeometry"],
    "alpha_policy": ["AlphaPolicyTests"],
    "joint": ["UnresolvedRankTests", "JointBudgetTests"],
    "roster_window": ["RosterTests"],
    "shop_copy": ["CopyTests"],
    "rescan_budget": ["RescanBudgetTests"],
    "scan_window": ["PcScanTests"],
    "sequence57": ["SequenceTests"],
    "supply_model": ["SupplyTests"],
    "supply": ["GuardTests"],
    "supply_review": ["ReviewTests","SceneTests"],
    "wait_clock": ["WaitClockTests"],
    "core_carry": ["CarryTests"],
    "shop_folded": ["TestFoldedShop"],
    "shop_window": ["ShopWindowTests"],
    "shop_gate": ["ShopGateTests"],
    "supply_capture": ["CaptureTests", "HandoffTests"],
    "supply_route": ["SupplyRouteTests"],
    "hand_scan": ["ScopedHandScanTests"],
    "shop_guard62": ["ShopGuard62"],
    "mumu_supply_view": ["SupplyTests", "HandoffEvidenceTests", "AttachedObservationTests"],
    "supply_attach": ["AttachmentTests"],
    "mumu_supply_policy": ["Policy"],
    "phase_watch": ["PhaseWatch"],
    "draft_round.DraftHandoff": [
        "test_verified_ready_only_after_skip",
        "test_manual_battle_entry_and_interruption_do_not_authorize_a_draft",
        "test_no_wait_or_reopen_after_an_unbound_banner",
        "test_dropped_handoff_blocks_native_resume_and_turn_wait",
        "test_boundary_identifiers_after_ready_cannot_transfer_credit",
        "test_one_use_only_and_original_timestamp",
        "test_changed_context_or_visible_round_cannot_change_timer",
    ],
    "draft.DraftTests": ["test_invalidated_origin_blocks_pick_and_confirmation"],
    "supply_clock": ["SupplyClock"],
    "supply_rack": ["Guard"],
    "supply_native": ["NativeTests"],
    "supply_audit": ["SupplyAudit"],
    "joint_trial.JointTrial": ["test_clock_parity", "test_protect_core"],
    "ready_target57.ReadyTarget57": ["test_pc_keys_and_mouse", "test_click_regions_and_dialog"],
    "reward_budget.RewardBudget": [
        "test_sale_of_lucky_cant_start_at_19_seconds",
        "test_equip_classifies_item_only",
        "test_merge_requires_distinct_bases_and_live_ledger",
    ],
    "joint_cell.CellTests": [
        "test_missing_incompatible_or_changed_tile",
        "test_wrong_task_duplicate_and_ambiguous_inspections",
        "test_incomplete_swipe_never_credited",
    ],
    "joint_latency.TimingChecks": [
        "test_unverified_terminal_not_counted",
        "test_duplicates_and_cross_process_rejected",
        "test_cross_round_or_inconsistent_timing_not_accepted",
        "test_omitted_time_does_not_bridge_two_decisions",
        "test_native_filter",
    ],
    "tactic_clock": ["Chain"],
    "tactic_clock.Clock": [
        "test_frozen_display_does_not_validate_a_later_gesture",
        "test_late_pick_and_confirm_rejected",
        "test_order_rewind_types_and_nonfinite",
        "test_receipt_scoped_and_deadline_can_only_shorten",
        "test_changed_binding_stops_before_next_page",
    ],
    "briefing": ["BriefingTests"],
    "joint_audit.AuditTests": [
        "test_standard_prewarm_rejects_attached_round_or_preceding_prep",
        "test_standard_prewarm_distinguishes_squad_request_and_execution",
        "test_standard_prewarm_terminal_residue_is_not_a_settlement",
        "test_standard_prewarm_conflicts_are_versioned_and_reach_session_flags",
        "test_069_briefing_wait_and_sampling_are_not_gameplay",
        "test_unrecognized_desktop_version_cannot_bypass_audit",
        "test_069_ready_requires_one_native_submission",
        "test_068_rechecks_unchanged_briefing_style",
        "test_068_style_evidence_is_bound_to_each_preparation",
        "test_068_briefing_rejects_wrong_context_and_missing_pool",
        "test_067_sale_uid_is_spent_once_per_match",
        "test_067_new_purchase_does_not_restore_a_sold_uid",
        "test_067_missing_sale_action_with_native_witness",
        "test_066_sale_receipts_each_require_their_own_input",
        "test_066_noop_and_recovery_do_not_claim_shop_inputs",
        "test_066_rotated_native_input_identity_and_damage",
        "test_064_input_floor_recomputed_from_the_effective_deadline",
        "test_065_scan_applied_is_boolean_or_absent",
        "test_065_recovery_cannot_lend_a_sale_to_another_round",
        "test_ready_063_second_check_keeps_native_click_deadline",
        "test_joint_native_abort_requires_a_selected_terminal",
        "test_worker_stop_without_a_json_row_breaks_the_match",
        "test_invalid_identity_or_worker_decision_is_excluded",
        "test_manual_roster_on_either_log_breaks_continuity",
        "test_clock_and_recovery_counts_must_agree_with_worker",
        "test_clock_shortening_and_scan_bounds",
        "test_core_guard_requires_original_target_receipt_and_consistent_roster",
        "test_disconnect_or_leave_invalidates_otherwise_normal_results",
        "test_early_layout_cannot_hide_a_replaced_or_impossible_proposal",
        "test_early_layout_counts_only_confirmed_outcomes",
        "test_early_layout_rechecks_receipts_budget_and_counts",
        "test_missing_duplicated_or_late_ready",
        "test_mixed_sessions_and_aborts",
        "test_battle_wait_cannot_be_backfilled_by_later_ready",
        "test_new_ready_identity_on_both_devices_and_all_receipt_shapes",
        "test_no_input_recovery_needs_two_distinct_current_board_frames",
        "test_partial_active_control_not_counted",
        "test_ready_after_delay_checks_the_matching_recovery_branch",
        "test_ready_hud_budget_can_shorten_but_cannot_extend_the_deadline",
        "test_ready_061_deadline_and_confirmation",
        "test_ready_061_breaks_interrupt",
        "test_ready_061_rank_needs_current_calibration",
        "test_ready_061_budget_and_identity",
        "test_ready_062_round_limit_rejects_impossible_hud_and_initial_budget",
        "test_062_mumu_supply_input_without_text_rows",
        "test_062_supply_non_inputs_and_other_drafts_do_not_count",
        "test_live_recovery_without_text_rows_breaks_continuity",
        "test_live_recovery_polling_and_failed_actions_are_not_completed_recoveries",
        "test_live_recovery_needs_action_result_in_the_same_process_and_match",
        "test_ready_identity_needs_two_ordered_integer_reads_and_consistent_budget",
        "test_recovery_cannot_follow_ready_or_overlap_its_click_window",
        "test_reject_joined_stages_and_reward_command_reuse",
        "test_timing_budget_and_unconfirmed_status_cannot_pass",
        "test_unsent_handoff_counts_ready_but_never_counts_the_failed_move",
        "test_unsent_recovery_binds_ready_clock_to_second_frame_and_mode",
        "test_unsent_after_withdrawal_uses_actual_slot_and_preserves_other_hand",
        "test_unsent_verified_board_requires_current_round_and_integer_count",
        "test_successful_deployment_cannot_also_be_unsent_or_in_hand",
        "test_unsent_recovery_rejects_impossible_initial_clock",
        "test_verified_recovery_receipt_requires_same_round_board_and_device",
    ],
}


def main():
    os.environ.pop("ARK_DESKTOP_REPLAY_ROOT", None)
    sys.path.insert(0, str(Path.cwd() / "tests"))
    names = [f"test_desktop_{module}.{case}" for module, cases in SUITES.items() for case in cases]
    names += ["test_ark_joint_progress", "test_joint_review", "test_ark_branch_rank.RecordTests",
              "test_ark_branch_audit.BranchAuditTests", "test_ark_split_rank.SplitTests",
              "test_ark_paid_risk.PaidRiskTests", "test_ark_purchase_features.PurchaseTests",
              "test_ark_standard_fit.StandardFit"]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful() or bool(result.skipped) or result.testsRun < 400)


if __name__ == "__main__":
    raise SystemExit(main())
