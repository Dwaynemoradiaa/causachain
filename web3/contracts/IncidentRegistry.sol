// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * CausaChain — IncidentRegistry
 * ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 * Immutable on-chain log of every root cause incident
 * detected by the causal engine.
 *
 * Deploy on Ethereum Sepolia testnet (free):
 *   1. Go to https://remix.ethereum.org
 *   2. Paste this file
 *   3. Compile with Solidity 0.8.19
 *   4. Deploy to Sepolia (get free ETH from sepoliafaucet.com)
 *   5. Copy contract address → docker-compose.yml REGISTRY_CONTRACT_ADDR
 */
contract IncidentRegistry {

    struct Incident {
        uint256 id;
        string  rootCause;
        uint8   confidence;       // 0–100
        uint32  affectedCount;
        bool    slaBreached;
        uint256 timestamp;
        address reportedBy;
    }

    Incident[] public incidents;
    address    public owner;

    event IncidentLogged(
        uint256 indexed id,
        string  rootCause,
        uint8   confidence,
        uint256 timestamp
    );

    modifier onlyOwner() {
        require(msg.sender == owner, "Not authorized");
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    function logIncident(
        string  memory rootCause,
        uint8          confidence,
        uint32         affectedCount,
        bool           slaBreached
    ) external {
        uint256 id = incidents.length;
        incidents.push(Incident({
            id:            id,
            rootCause:     rootCause,
            confidence:    confidence,
            affectedCount: affectedCount,
            slaBreached:   slaBreached,
            timestamp:     block.timestamp,
            reportedBy:    msg.sender
        }));
        emit IncidentLogged(id, rootCause, confidence, block.timestamp);
    }

    function getIncident(uint256 id) external view returns (Incident memory) {
        require(id < incidents.length, "Incident not found");
        return incidents[id];
    }

    function totalIncidents() external view returns (uint256) {
        return incidents.length;
    }
}
