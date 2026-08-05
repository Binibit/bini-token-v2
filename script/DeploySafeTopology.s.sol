// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Script} from "forge-std/Script.sol";
import {Safe} from "safe-smart-account/contracts/Safe.sol";
import {SafeProxy} from "safe-smart-account/contracts/proxies/SafeProxy.sol";
import {SafeProxyFactory} from "safe-smart-account/contracts/proxies/SafeProxyFactory.sol";
import {MultiSend} from "safe-smart-account/contracts/libraries/MultiSend.sol";

/**
 * @notice Deploys the pinned Safe 1.4.1 singleton/factory/MultiSend when requested and exactly
 * twelve chain-specific 2-of-3 proxies. The fallback handler, modules and guard remain unset.
 */
contract DeploySafeTopology is Script {
    uint256 internal constant SAFE_COUNT = 12;

    event SafeProxyForPurpose(uint256 indexed purposeIndex, address indexed proxy);

    struct Deployment {
        address singleton;
        address factory;
        address multiSend;
        address[SAFE_COUNT] safes;
    }

    function run() external returns (Deployment memory deployed) {
        uint256 expectedChainId = vm.envUint("BINI_V2_EXPECTED_CHAIN_ID");
        require(block.chainid == expectedChainId, "UNEXPECTED_CHAIN_ID");
        require(block.chainid != 1 || vm.envOr("BINI_ALLOW_MAINNET_SAFE_DEPLOY", false), "MAINNET_NOT_CONFIRMED");

        address[] memory owners = new address[](3);
        owners[0] = vm.envAddress("BINI_TEST_SIGNER_1");
        owners[1] = vm.envAddress("BINI_TEST_SIGNER_2");
        owners[2] = vm.envAddress("BINI_TEST_SIGNER_3");
        require(owners[0] != address(0) && owners[1] != address(0) && owners[2] != address(0), "ZERO_OWNER");
        require(owners[0] != owners[1] && owners[0] != owners[2] && owners[1] != owners[2], "DUPLICATE_OWNER");

        bool deployInfrastructure = vm.envOr("BINI_SAFE_DEPLOY_INFRASTRUCTURE", false);
        uint256 saltBase = vm.envUint("BINI_SAFE_SALT_BASE");
        uint256 startIndex = vm.envOr("BINI_SAFE_START_INDEX", uint256(0));
        require(startIndex < SAFE_COUNT, "INVALID_START_INDEX");

        vm.startBroadcast();
        if (deployInfrastructure) {
            deployed.singleton = address(new Safe());
            deployed.factory = address(new SafeProxyFactory());
            deployed.multiSend = address(new MultiSend());
        } else {
            deployed.singleton = vm.envAddress("BINI_SAFE_SINGLETON");
            deployed.factory = vm.envAddress("BINI_SAFE_PROXY_FACTORY");
            deployed.multiSend = vm.envAddress("BINI_SAFE_MULTISEND");
        }

        require(deployed.singleton.code.length > 0, "SINGLETON_NOT_DEPLOYED");
        require(deployed.factory.code.length > 0, "FACTORY_NOT_DEPLOYED");
        require(deployed.multiSend.code.length > 0, "MULTISEND_NOT_DEPLOYED");

        bytes memory initializer = abi.encodeCall(
            Safe.setup, (owners, 2, address(0), bytes(""), address(0), address(0), 0, payable(address(0)))
        );
        for (uint256 i = 0; i < SAFE_COUNT; ++i) {
            address predicted = _proxyAddress(deployed.factory, deployed.singleton, initializer, saltBase + i);
            if (i >= startIndex && predicted.code.length == 0) {
                SafeProxy proxy = SafeProxyFactory(deployed.factory)
                    .createChainSpecificProxyWithNonce(deployed.singleton, initializer, saltBase + i);
                predicted = address(proxy);
                emit SafeProxyForPurpose(i, predicted);
            }
            deployed.safes[i] = predicted;
        }
        vm.stopBroadcast();
    }

    function _proxyAddress(address factory, address singleton, bytes memory initializer, uint256 saltNonce)
        internal
        view
        returns (address)
    {
        bytes32 salt = keccak256(abi.encodePacked(keccak256(initializer), saltNonce, block.chainid));
        bytes memory deploymentData = abi.encodePacked(type(SafeProxy).creationCode, uint256(uint160(singleton)));
        bytes32 digest = keccak256(abi.encodePacked(bytes1(0xff), factory, salt, keccak256(deploymentData)));
        return address(uint160(uint256(digest)));
    }
}
