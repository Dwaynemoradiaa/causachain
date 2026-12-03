// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * CausaChain — SLAContract
 * ━━━━━━━━━━━━━━━━━━━━━━━━
 * One contract per microservice.
 * Encodes SLA terms and automatically penalises
 * services when a breach is reported by the causal engine.
 *
 * Deploy one instance per service on Sepolia.
 */
contract SLAContract {

    string  public serviceName;
    uint256 public targetUptimeBps;   // e.g. 9990 = 99.90%
    uint256 public maxLatencyMs;      // e.g. 200
    uint256 public penaltyTokens;     // deducted per breach
    uint256 public slashBalance;      // starts at 10000

    address public owner;
    address public causalEngine;      // only engine can report breaches

    struct Breach {
        uint256 timestamp;
        uint256 downtimeSeconds;
        string  rootCause;
        uint256 penalty;
    }

    Breach[] public breaches;

    event SLABreached(
        string  serviceName,
        uint256 downtimeSeconds,
        string  rootCause,
        uint256 penaltyApplied
    );

    modifier onlyEngine() {
        require(msg.sender == causalEngine || msg.sender == owner,
                "Only causal engine can report breaches");
        _;
    }

    constructor(
        string memory _serviceName,
        uint256       _targetUptimeBps,
        uint256       _maxLatencyMs,
        uint256       _penaltyTokens
    ) {
        serviceName      = _serviceName;
        targetUptimeBps  = _targetUptimeBps;
        maxLatencyMs     = _maxLatencyMs;
        penaltyTokens    = _penaltyTokens;
        slashBalance     = 10000;
        owner            = msg.sender;
        causalEngine     = msg.sender;
    }

    function setCausalEngine(address _engine) external {
        require(msg.sender == owner, "Not owner");
        causalEngine = _engine;
    }

    function reportBreach(
        uint256       downtimeSeconds,
        string memory rootCause
    ) external onlyEngine {
        uint256 penalty = penaltyTokens;
        if (slashBalance >= penalty) {
            slashBalance -= penalty;
        } else {
            slashBalance = 0;
        }

        breaches.push(Breach({
            timestamp:       block.timestamp,
            downtimeSeconds: downtimeSeconds,
            rootCause:       rootCause,
            penalty:         penalty
        }));

        emit SLABreached(serviceName, downtimeSeconds, rootCause, penalty);
    }

    function totalBreaches() external view returns (uint256) {
        return breaches.length;
    }

    function getBreach(uint256 i) external view returns (Breach memory) {
        return breaches[i];
    }
}
