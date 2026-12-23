// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "catbond/TriggerBase.sol";

/// @title ApiTrigger
/// @notice The trigger every DEAL 011 (API-based) bond settles on. Nothing in
///         it is specific to one data source: what it measures is fixed by
///         the deal's trigger spec, whose SHA-256 is stored as `valuePath`.
///         Reports are the spec's evaluated value as a ratio scaled by 1e9
///         (units "ratio_1e9"), so every bond on it uses a threshold of 1e9.
///         See DEAL 011/PLAN.md §4.
contract ApiTrigger is TriggerBase {
    constructor(
        address _owner,
        address _reporter,
        string memory _productId,
        uint256 _version,
        string memory _specHash,
        uint256 _maxReportAge,
        string memory _endpoint
    ) TriggerBase(_owner, _reporter, _productId, _version, _specHash, "ratio_1e9", _maxReportAge, _endpoint) {}
}
