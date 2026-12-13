// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title TradeLedger: electronic Bills of Lading (eBL) shared by carrier, shipper, bank, consignee and customs.
/// @notice Only fingerprints (hashes) go on-chain. The documents themselves stay with the parties.
///         The chain answers three questions no single party's database can answer for everyone else:
///           1. Is this the document the carrier really issued?   (bolHash, bundleRoot)
///           2. Who owns the goods right now?                     (holder)
///           3. Has anyone already issued / released this cargo?  (status: one bill per invoice, one release)
contract TradeLedger {
    enum Status { None, Issued, Surrendered, Delivered }
    enum Role { None, Carrier, Customs }

    struct Bill {
        bytes32 bolHash;     // SHA-256 of the Bill of Lading PDF
        bytes32 bundleRoot;  // Merkle root over every document of the shipment (BoL, quote, customs entry, data record)
        address carrier;     // issuer
        address shipper;     // first holder
        address consignee;   // the only party that may surrender the bill to take delivery
        address holder;      // current holder = whoever controls the goods
        Status status;
        bool customsCleared;
        uint64 issuedAt;
        uint16 version;      // 1 on issue, +1 on each amendment
        uint16 transfers;
    }

    address public immutable admin;
    mapping(address => Role) public roles;
    mapping(bytes32 => Bill) private bills;
    mapping(bytes32 => string) public refOf; // shipment id -> human reference (invoice number)
    bytes32[] public shipmentIds;

    event RoleGranted(address indexed account, Role role);
    event BillIssued(bytes32 indexed id, string ref, bytes32 bolHash, bytes32 bundleRoot, address indexed carrier, address shipper, address consignee);
    event BillAmended(bytes32 indexed id, uint16 version, bytes32 bolHash, bytes32 bundleRoot, string reason);
    event BillTransferred(bytes32 indexed id, address indexed from, address indexed to);
    event CustomsCleared(bytes32 indexed id, bytes32 entryHash, address indexed officer);
    event BillSurrendered(bytes32 indexed id, address indexed by);
    event GoodsDelivered(bytes32 indexed id, address indexed carrier);

    constructor() {
        admin = msg.sender;
    }

    modifier onlyRole(Role r) {
        require(roles[msg.sender] == r, r == Role.Carrier ? "only a registered carrier" : "only customs");
        _;
    }

    modifier exists(bytes32 id) {
        require(bills[id].status != Status.None, "no bill for this shipment");
        _;
    }

    function grantRole(address account, Role role) external {
        require(msg.sender == admin, "only admin");
        roles[account] = role;
        emit RoleGranted(account, role);
    }

    /// Carrier issues the eBL. One bill per shipment id: a second issue for the same invoice reverts,
    /// which is how duplicate-BoL / double-financing fraud is stopped.
    function issue(bytes32 id, string calldata ref, bytes32 bolHash, bytes32 bundleRoot, address shipper, address consignee)
        external onlyRole(Role.Carrier)
    {
        require(bills[id].status == Status.None, "bill already issued for this shipment");
        require(bolHash != bytes32(0) && bundleRoot != bytes32(0), "empty hash");
        require(shipper != address(0) && consignee != address(0), "missing party");
        bills[id] = Bill(bolHash, bundleRoot, msg.sender, shipper, consignee, shipper, Status.Issued, false, uint64(block.timestamp), 1, 0);
        refOf[id] = ref;
        shipmentIds.push(id);
        emit BillIssued(id, ref, bolHash, bundleRoot, msg.sender, shipper, consignee);
    }

    /// The issuing carrier may correct the documents only while the shipper still holds the bill.
    /// Once a bank or buyer holds it, nobody can quietly swap the document they paid against.
    /// The old hash is not erased: it stays in the BillIssued / BillAmended event history.
    function amend(bytes32 id, bytes32 bolHash, bytes32 bundleRoot, string calldata reason) external exists(id) {
        Bill storage b = bills[id];
        require(msg.sender == b.carrier, "only the issuing carrier");
        require(b.status == Status.Issued && b.holder == b.shipper, "bill already negotiated");
        require(bolHash != bytes32(0) && bundleRoot != bytes32(0), "empty hash");
        b.bolHash = bolHash;
        b.bundleRoot = bundleRoot;
        b.version += 1;
        emit BillAmended(id, b.version, bolHash, bundleRoot, reason);
    }

    /// Endorsement: the current holder hands title to someone else (shipper -> bank -> consignee).
    function transfer(bytes32 id, address to) external exists(id) {
        Bill storage b = bills[id];
        require(b.status == Status.Issued, "bill is not transferable");
        require(msg.sender == b.holder, "only the current holder");
        require(to != address(0) && to != b.holder, "bad recipient");
        emit BillTransferred(id, b.holder, to);
        b.holder = to;
        b.transfers += 1;
    }

    function clearCustoms(bytes32 id, bytes32 entryHash) external onlyRole(Role.Customs) exists(id) {
        Bill storage b = bills[id];
        require(b.status != Status.Delivered, "already delivered");
        require(!b.customsCleared, "already cleared");
        b.customsCleared = true;
        emit CustomsCleared(id, entryHash, msg.sender);
    }

    /// At destination the consignee, holding the bill, surrenders it to the carrier to claim the cargo.
    function surrender(bytes32 id) external exists(id) {
        Bill storage b = bills[id];
        require(b.status == Status.Issued, "bill is not active");
        require(msg.sender == b.holder, "only the current holder");
        require(b.holder == b.consignee, "only the named consignee can take delivery");
        b.status = Status.Surrendered;
        emit BillSurrendered(id, msg.sender);
    }

    /// The carrier releases the goods exactly once, and only after customs clearance.
    function deliver(bytes32 id) external exists(id) {
        Bill storage b = bills[id];
        require(msg.sender == b.carrier, "only the issuing carrier");
        require(b.status == Status.Surrendered, "bill not surrendered");
        require(b.customsCleared, "customs not cleared");
        b.status = Status.Delivered;
        emit GoodsDelivered(id, msg.sender);
    }

    // ---------------------------------------------------------------- views

    function getBill(bytes32 id) external view returns (Bill memory) {
        return bills[id];
    }

    function shipmentCount() external view returns (uint256) {
        return shipmentIds.length;
    }

    function verifyBol(bytes32 id, bytes32 fileHash) external view returns (bool) {
        return bills[id].status != Status.None && bills[id].bolHash == fileHash;
    }

    /// Merkle proof check: is `leaf` (a document's SHA-256) one of the documents committed in the bundle root?
    /// Pairs are hashed in sorted order, so the proof needs no left/right flags.
    function verifyDocument(bytes32 id, bytes32 leaf, bytes32[] calldata proof) external view returns (bool) {
        bytes32 node = leaf;
        for (uint256 i = 0; i < proof.length; i++) {
            bytes32 p = proof[i];
            node = node < p ? keccak256(abi.encodePacked(node, p)) : keccak256(abi.encodePacked(p, node));
        }
        return bills[id].status != Status.None && node == bills[id].bundleRoot;
    }
}
