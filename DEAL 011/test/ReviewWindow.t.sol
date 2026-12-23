// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "forge-std/Test.sol";
import "catbond/CatBond.sol";
import "catbond/TriggerBase.sol";
import {MockUSDC, TestTriggerConfigurable} from "./CatBond.t.sol";

/// @dev DEAL 011 review window (PLAN.md §4.1). Values are 1e9-scaled ratios as
///      the NOAA evaluator posts them; every bond's threshold is 1e9.
contract ReviewWindowTest is Test {
    address sponsor  = address(0xA1);
    address company  = address(0xA2);
    address investor = address(0xB1);
    address stranger = address(0xCC);

    uint256 constant THRESHOLD = 1e9;
    uint256 constant SANDY     = 1_102_583_333;   // replayed Sandy value
    uint256 constant CALM      = 609_083_333;     // a calm week
    uint256 constant WINDOW    = 45 days;
    uint256 constant MAX_AGE   = 2 days;          // NOAA product max_report_age
    uint256 constant PRINCIPAL = 25_000e6;
    uint256 constant TERM      = 365 days;

    MockUSDC usdc;
    TestTriggerConfigurable trig;
    CatBond bond;

    function _deploy(uint256 window) internal returns (CatBond b) {
        b = new CatBond(
            sponsor, company, address(trig), THRESHOLD, address(usdc),
            uint16(500), PRINCIPAL, PRINCIPAL, 1, TERM, window,
            "Test Seller", "deal-011", new CatBond.ExposureRegion[](0)
        );
    }

    function setUp() public {
        usdc = new MockUSDC();
        trig = new TestTriggerConfigurable(company, company, MAX_AGE);
        bond = _deploy(WINDOW);

        uint256 budget = bond.requiredCouponBudget();
        uint256 withFee = budget + budget * 50 / 10_000;
        usdc.mint(sponsor, withFee);
        vm.startPrank(sponsor);
        usdc.approve(address(bond), withFee);
        bond.fundCouponBudget();
        vm.stopPrank();

        uint256 p = PRINCIPAL + PRINCIPAL * 50 / 10_000;
        usdc.mint(investor, p);
        vm.startPrank(investor);
        usdc.approve(address(bond), p);
        bond.deposit(PRINCIPAL, PRINCIPAL);
        vm.stopPrank();

        bond.closeSubscription();   // fully subscribed, so it closes at once
        vm.warp(bond.activeStart() + 30 days);
    }

    function _report(uint256 value) internal {
        vm.prank(company);
        trig.postReport(value, bytes32("evidence"));
    }

    function _startReview() internal {
        _report(SANDY);
        vm.prank(stranger);
        bond.startReview();
    }

    function _status() internal view returns (CatBond.Status) {
        return bond.status();
    }

    // ── starting a review ────────────────────────────────────────────────────

    function test_StartReview_AnyoneCan_RecordsReportAndDeadline_NoMoneyMoves() public {
        uint256 held = usdc.balanceOf(address(bond));
        _startReview();

        assertEq(uint(_status()), uint(CatBond.Status.InReview));
        (uint256 value, uint256 reportedAt, uint256 startedAt, uint256 deadline, uint256 count) = bond.review();
        assertEq(value, SANDY);
        assertEq(reportedAt, block.timestamp);
        assertEq(startedAt, block.timestamp);
        assertEq(deadline, block.timestamp + WINDOW);
        assertEq(count, 1);
        assertEq(usdc.balanceOf(address(bond)), held, "no money moves on review start");
    }

    function test_StartReview_RevertsBelowThreshold() public {
        _report(CALM);
        vm.expectRevert(CatBond.TriggerNotFired.selector);
        bond.startReview();
    }

    function test_StartReview_RevertsOnStaleReport() public {
        _report(SANDY);
        vm.warp(block.timestamp + MAX_AGE + 1);
        vm.expectRevert(CatBond.StaleReport.selector);
        bond.startReview();
    }

    function test_StartReview_RevertsWhenAlreadyInReview() public {
        _startReview();
        vm.expectRevert(abi.encodeWithSelector(CatBond.WrongStatus.selector, CatBond.Status.Active, CatBond.Status.InReview));
        bond.startReview();
    }

    // ── company confirms ─────────────────────────────────────────────────────

    function test_Settle_FromReview_PaysSponsor() public {
        _startReview();
        vm.warp(block.timestamp + 3 days);   // report is now stale; review doesn't care
        vm.prank(company);
        bond.settle();

        assertEq(uint(_status()), uint(CatBond.Status.Triggered));
        assertEq(usdc.balanceOf(sponsor), PRINCIPAL);
    }

    function test_Settle_FromReview_RevertsIfCorrectedBelowThreshold() public {
        _startReview();
        vm.warp(block.timestamp + 1 days);
        _report(CALM);
        vm.prank(company);
        vm.expectRevert(CatBond.TriggerNotFired.selector);
        bond.settle();
    }

    function test_Settle_FromReview_OnlyCompany() public {
        _startReview();
        vm.prank(stranger);
        vm.expectRevert(CatBond.NotCompanyWallet.selector);
        bond.settle();
    }

    function test_Settle_RevertsWhenMatured() public {
        _report(CALM);
        vm.warp(bond.maturity());
        _report(CALM);
        vm.prank(company);
        bond.markMatured();
        vm.prank(company);
        vm.expectRevert(abi.encodeWithSelector(CatBond.WrongStatus.selector, CatBond.Status.InReview, CatBond.Status.Matured));
        bond.settle();
    }

    // ── company corrects ─────────────────────────────────────────────────────

    function test_ClearReview_CorrectedReportReturnsToActive() public {
        _startReview();
        vm.warp(block.timestamp + 10 days);
        _report(CALM);
        vm.prank(company);
        bond.clearReview();

        assertEq(uint(_status()), uint(CatBond.Status.Active));
        (uint256 value,,, uint256 deadline,) = bond.review();
        assertEq(value, 0);
        assertEq(deadline, 0);

        // A later real event can still start a fresh review.
        vm.warp(block.timestamp + 30 days);
        _startReview();
        assertEq(uint(_status()), uint(CatBond.Status.InReview));
    }

    function test_ClearReview_CorrectionInTheSameSecondCounts() public {
        _startReview();
        _report(CALM);                       // no time passes
        vm.prank(company);
        bond.clearReview();
        assertEq(uint(_status()), uint(CatBond.Status.Active));
    }

    function test_ClearReview_NeedsANewerReport() public {
        _startReview();
        vm.prank(company);
        vm.expectRevert(CatBond.NoCorrectedReport.selector);
        bond.clearReview();
    }

    function test_ClearReview_NeedsTheCorrectionBelowThreshold() public {
        _startReview();
        vm.warp(block.timestamp + 1 days);
        _report(SANDY + 1);
        vm.prank(company);
        vm.expectRevert(CatBond.TriggerAlreadyFired.selector);
        bond.clearReview();
    }

    function test_ClearReview_OnlyCompany() public {
        _startReview();
        vm.warp(block.timestamp + 1 days);
        _report(CALM);
        vm.prank(stranger);
        vm.expectRevert(CatBond.NotCompanyWallet.selector);
        bond.clearReview();
    }

    function test_ClearReview_RevertsOnceWindowEnds() public {
        _startReview();
        vm.warp(block.timestamp + 1 days);
        _report(CALM);
        vm.warp(block.timestamp + WINDOW);
        vm.prank(company);
        vm.expectRevert(CatBond.ReviewWindowClosed.selector);
        bond.clearReview();
    }

    // ── nobody answers ───────────────────────────────────────────────────────

    function test_FinalizeReview_RevertsWhileWindowOpen() public {
        _startReview();
        vm.warp(block.timestamp + WINDOW - 1);
        vm.expectRevert(CatBond.ReviewWindowOpen.selector);
        bond.finalizeReview();
    }

    function test_FinalizeReview_IgnoredReviewStillPays() public {
        _startReview();
        vm.warp(block.timestamp + WINDOW);   // report is weeks past max_report_age
        vm.prank(stranger);
        bond.finalizeReview();

        assertEq(uint(_status()), uint(CatBond.Status.Triggered));
        assertEq(usdc.balanceOf(sponsor), PRINCIPAL);

        uint256 before = usdc.balanceOf(investor);
        vm.prank(investor);
        bond.claimCoupon();
        assertEq(usdc.balanceOf(investor) - before, PRINCIPAL * 500 / 10_000, "full coupon on trigger");
    }

    function test_FinalizeReview_UncalledCorrectionReturnsToActive() public {
        _startReview();
        vm.warp(block.timestamp + 5 days);
        _report(CALM);                       // posted, but clearReview never called
        vm.warp(block.timestamp + WINDOW);
        vm.prank(stranger);
        bond.finalizeReview();
        assertEq(uint(_status()), uint(CatBond.Status.Active));
        assertEq(usdc.balanceOf(sponsor), 0);
    }

    // ── other paths while in review ──────────────────────────────────────────

    function test_MarkMatured_BlockedInReview() public {
        vm.warp(bond.maturity() - 1 days);
        _startReview();
        vm.warp(bond.maturity() + 1);
        vm.prank(company);
        vm.expectRevert(abi.encodeWithSelector(CatBond.WrongStatus.selector, CatBond.Status.Active, CatBond.Status.InReview));
        bond.markMatured();
    }

    function test_ClaimCoupon_KeepsVestingInReview() public {
        _startReview();
        vm.prank(investor);
        bond.claimCoupon();
        assertGt(usdc.balanceOf(investor), 0);
    }

    function test_CalmTerm_Matures() public {
        vm.warp(bond.maturity());
        _report(CALM);
        vm.prank(company);
        bond.markMatured();
        vm.prank(investor);
        bond.withdrawPrincipal();
        assertEq(usdc.balanceOf(investor), PRINCIPAL + PRINCIPAL * 500 / 10_000);
        assertEq(usdc.balanceOf(address(bond)), 0);
    }

    // ── window is set at deploy ──────────────────────────────────────────────

    function test_Constructor_RejectsWindowOutOfRange() public {
        vm.expectRevert(CatBond.InvalidReviewWindow.selector);
        _deploy(0);
        vm.expectRevert(CatBond.InvalidReviewWindow.selector);
        _deploy(1 days - 1);
        vm.expectRevert(CatBond.InvalidReviewWindow.selector);
        _deploy(365 days + 1);
    }

    function testFuzz_Constructor_AnyDayCountFrom1To365(uint256 days_) public {
        days_ = bound(days_, 1, 365);
        CatBond b = _deploy(days_ * 1 days);
        assertEq(b.reviewWindow(), days_ * 1 days);
    }
}
