// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "forge-std/Script.sol";
import "forge-std/console2.sol";
import "../src/RDX.sol";
import "../src/ApiTrigger.sol";
import "catbond/CatBond.sol";

/// @notice Deploys one DEAL 011 bond and its trigger. Generic: every deal
///         detail comes from the environment, set by deploy.py from a deal
///         file and its validated spec. Run it through deploy.py, which also
///         verifies the result on chain.
///
///   Required: SPONSOR, COMPANY, REPORTER, COUPON_BPS, COVERAGE, MIN_INVEST,
///   SUB_DURATION, TERM_DURATION, REVIEW_WINDOW, SELLER_NAME, DEAL_ID,
///   SPEC_HASH, PRODUCT_ID, PRODUCT_VERSION, MAX_REPORT_AGE, ENDPOINT.
///   Optional: TOKEN (unset on a local chain deploys a test RDX and mints
///   LOCAL_FUND_AMOUNT to each LOCAL_FUND address), EXPOSURE_REGIONS and
///   EXPOSURE_PCTS (comma-separated, same length).
contract DeployDeal is Script {
    /// @dev 1.0 as a 1e9-scaled ratio: the threshold of every DEAL 011 bond.
    uint256 constant THRESHOLD = 1e9;

    function run() external {
        address sponsor  = vm.envAddress("SPONSOR");
        address company  = vm.envAddress("COMPANY");
        address reporter = vm.envAddress("REPORTER");
        address token    = vm.envOr("TOKEN", address(0));

        CatBond.ExposureRegion[] memory exposure = _exposure();

        vm.startBroadcast();

        if (token == address(0)) {
            require(block.chainid == 31337, "TOKEN is required off a local chain");
            RDX rdx = new RDX(msg.sender);
            address[] memory fund = vm.envOr("LOCAL_FUND", ",", new address[](0));
            uint256 amount = vm.envOr("LOCAL_FUND_AMOUNT", uint256(0));
            for (uint256 i = 0; i < fund.length; i++) rdx.mint(fund[i], amount);
            token = address(rdx);
        }

        ApiTrigger trigger = new ApiTrigger(
            company,
            reporter,
            vm.envString("PRODUCT_ID"),
            vm.envUint("PRODUCT_VERSION"),
            vm.envString("SPEC_HASH"),
            vm.envUint("MAX_REPORT_AGE"),
            vm.envString("ENDPOINT")
        );

        CatBond bond = new CatBond(
            sponsor,
            company,
            address(trigger),
            THRESHOLD,
            token,
            uint16(vm.envUint("COUPON_BPS")),
            vm.envUint("COVERAGE"),
            vm.envUint("MIN_INVEST"),
            vm.envUint("SUB_DURATION"),
            vm.envUint("TERM_DURATION"),
            vm.envUint("REVIEW_WINDOW"),
            vm.envString("SELLER_NAME"),
            vm.envString("DEAL_ID"),
            exposure
        );

        vm.stopBroadcast();

        console2.log("token  ", token);
        console2.log("trigger", address(trigger));
        console2.log("bond   ", address(bond));
    }

    function _exposure() internal view returns (CatBond.ExposureRegion[] memory out) {
        string[] memory regions = vm.envOr("EXPOSURE_REGIONS", ",", new string[](0));
        uint256[] memory pcts   = vm.envOr("EXPOSURE_PCTS", ",", new uint256[](0));
        require(regions.length == pcts.length, "EXPOSURE_REGIONS and EXPOSURE_PCTS differ in length");
        out = new CatBond.ExposureRegion[](regions.length);
        for (uint256 i = 0; i < regions.length; i++) {
            require(pcts[i] <= 100, "exposure pct over 100");
            out[i] = CatBond.ExposureRegion({region: regions[i], pct: uint16(pcts[i])});
        }
    }
}
