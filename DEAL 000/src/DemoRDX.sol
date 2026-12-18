// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "./RDX.sol";

/// @title DemoRDX — RDX for a public testnet demo
/// @notice Test money with no value: not backed by or redeemable for dollars.
///         Same token as RDX, with the demo wallets funded at deploy, so the
///         whole setup is one transaction that any wallet can send.
contract DemoRDX is RDX {
    constructor(address initialOwner, address[] memory holders, uint256 amountEach) RDX(initialOwner) {
        for (uint256 i = 0; i < holders.length; i++) {
            _mint(holders[i], amountEach);
        }
    }
}
