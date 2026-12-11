
"""Create grouped IK/FK constraints for selected RK joint hierarchies.

Select one or more RK joints or groups containing them, then select the IK/FK
switch control last. The two-digit token immediately before "RK" is treated
as a per-joint index and omitted from the toggle name. For example,
R_Arm_01_RK_Jnt and R_Arm_02_RK_Jnt use R_Arm_IKFK, while
L_Leg_01_Segment_01_RK_Jnt uses L_Leg_01_Segment_IKFK.
The attributes are keyable floats from 0 to 1.
Visibility controls are found by tracing upstream constraints and IK handles
to NURBS-curve transforms.
"""

import maya.cmds as cmds


def _short_name(node):
    """Return the object name without its DAG namespace or hierarchy path."""
    return node.rsplit("|", 1)[-1]


def _replace_rk_with(name, replacement):
    """Replace the RK token in a joint name with IK or FK."""
    rk_index = name.find("RK")
    if rk_index == -1:
        return None
    return name[:rk_index] + replacement + name[rk_index + 2:]


def _switch_attribute_name(rk_joint_name):
    """
    Return the attribute name derived from an RK joint name.

    The text before RK is kept except for a final two-digit index token.
    """
    rk_index = rk_joint_name.find("RK")
    prefix = rk_joint_name[:rk_index] if rk_index != -1 else rk_joint_name
    prefix = prefix.rstrip("_")
    # Drop a trailing two-digit joint index so related joints share a switch.
    prefix_parts = prefix.rsplit("_", 1)
    if len(prefix_parts) == 2 and len(prefix_parts[1]) == 2:
        if prefix_parts[1].isdigit():
            prefix = prefix_parts[0]
    prefix = prefix.strip("_").strip(":")

    if prefix:
        attribute_name = "{}_IKFK".format(prefix)
    else:
        attribute_name = "IKFK"

    # Maya attribute names cannot contain punctuation or start with a digit.
    valid_characters = []
    for character in attribute_name:
        if character.isalnum() or character == "_":
            valid_characters.append(character)
        elif not valid_characters or valid_characters[-1] != "_":
            valid_characters.append("_")

    attribute_name = "".join(valid_characters)
    if attribute_name and attribute_name[0].isdigit():
        attribute_name = "_" + attribute_name
    return attribute_name


def _ensure_float_attribute(control, attribute_name):
    """Create or validate a keyable float IK/FK switch attribute."""
    if cmds.attributeQuery(attribute_name, node=control, exists=True):
        attribute = "{}.{}".format(control, attribute_name)
        attribute_type = cmds.getAttr(attribute, type=True)
        if attribute_type != "float":
            cmds.warning(
                "The switch attribute '{}.{}' is not float data. "
                "Constraint setup skipped for this switch.".format(
                    control,
                    attribute_name,
                )
            )
            return False
        cmds.addAttr(
            attribute,
            edit=True,
            minValue=0.0,
            maxValue=1.0,
            keyable=True,
        )
        return True

    cmds.addAttr(
        control,
        longName=attribute_name,
        attributeType="float",
        min=0.0,
        max=1.0,
        defaultValue=0.5,
        keyable=True,
    )
    return True


def _find_constraint_controls(node, visited=None):
    """Find NURBS-curve controls driving a node through constraints."""
    if visited is None:
        visited = set()
    if node in visited:
        return []
    # Rig graphs can loop through constraints, so don't revisit a node.
    visited.add(node)

    controls = []
    # Constraint target transforms are the useful upstream links to controllers.
    constraint_nodes = [
        incoming
        for incoming in cmds.listConnections(
            node,
            source=True,
            destination=False,
        ) or []
        if cmds.nodeType(incoming).endswith("Constraint")
    ]

    for constraint in constraint_nodes:
        targets = cmds.listConnections(
            constraint,
            source=True,
            destination=False,
        ) or []
        for target in targets:
            target_type = cmds.nodeType(target)
            if target_type not in ("transform", "joint"):
                continue

            if target_type == "transform" and _has_nurbs_curve(target):
                controls.append(target)
            else:
                controls.extend(_find_constraint_controls(target, visited))

    return list(dict.fromkeys(controls))


def _has_nurbs_curve(node):
    """Return whether a transform has a visible NURBS-curve shape."""
    if cmds.nodeType(node) != "transform":
        return False

    shapes = cmds.listRelatives(
        node,
        shapes=True,
        noIntermediate=True,
        fullPath=True,
    ) or []
    return any(cmds.nodeType(shape) == "nurbsCurve" for shape in shapes)


def _find_parent_curve_control(node):
    """Find the nearest NURBS-curve control above a DAG node."""
    parents = cmds.listRelatives(
        node,
        parent=True,
        fullPath=True,
    ) or []
    current = parents[0] if parents else None

    while current:
        if cmds.nodeType(current) == "transform" and _has_nurbs_curve(current):
            return [current]
        parents = cmds.listRelatives(
            current,
            parent=True,
            fullPath=True,
        ) or []
        current = parents[0] if parents else None
    return []


def _find_ik_pull_vector_controls(handle):
    """Find transform targets connected through an IK pole-vector constraint."""
    constraints = cmds.listConnections(
        handle,
        source=True,
        destination=False,
        type="poleVectorConstraint",
    ) or []
    controls = []

    for constraint in constraints:
        targets = cmds.poleVectorConstraint(
            constraint,
            query=True,
            targetList=True,
        ) or []
        for target in targets:
            matches = cmds.ls(target, long=True) or [target]
            controls.extend(
                node for node in matches
                if cmds.nodeType(node) == "transform"
            )

    return list(dict.fromkeys(controls))


def _find_fk_control_group(attribute_name):
    """Find the FK control group named for the chain's IK/FK switch."""
    suffix = "_IKFK"
    if not attribute_name.endswith(suffix):
        return None

    chain_name = attribute_name[:-len(suffix)]
    group_name = "{}_FK_Ctrl_Grp".format(chain_name)
    groups = cmds.ls(group_name, type="transform", long=True) or []
    groups = [
        group for group in groups
        if _short_name(group) == group_name
    ]

    if len(groups) != 1:
        cmds.warning(
            "Expected one FK control group named '{}'; found {}.".format(
                group_name,
                len(groups),
            )
        )
        return None

    return groups[0]


def _find_joint_controls(joint):
    """Find constraint targets and IK controls that drive a joint."""
    controls = _find_constraint_controls(joint)

    # IK solvers can drive joints without a constraint directly on the joint.
    for handle in cmds.ls(type="ikHandle", long=True) or []:
        handle_joints = cmds.ikHandle(
            handle,
            query=True,
            jointList=True,
        ) or []
        handle_joints = cmds.ls(handle_joints, long=True) or handle_joints
        if joint not in handle_joints:
            continue

        handle_nodes = [handle]
        if not (cmds.listRelatives(handle, shapes=True, fullPath=True) or []):
            handle_nodes.extend(
                cmds.listRelatives(
                    handle,
                    parent=True,
                    fullPath=True,
                ) or []
            )
        for handle_node in handle_nodes:
            controls.extend(_find_constraint_controls(handle_node))
        controls.extend(_find_parent_curve_control(handle))
        controls.extend(_find_ik_pull_vector_controls(handle))

    return list(dict.fromkeys(controls))


def _get_visibility_group(control):
    """Find an unlocked parent group, skipping offset and locked groups."""
    parents = cmds.listRelatives(
        control,
        parent=True,
        fullPath=True,
    ) or []
    group = parents[0] if parents else None

    # Climb past offset groups and locked channels to find a usable target.
    while group:
        if cmds.nodeType(group) != "transform":
            return None
        visibility = "{}.visibility".format(group)
        if (
            "offset" not in _short_name(group).lower()
            and not _has_nurbs_curve(group)
            and not cmds.getAttr(visibility, lock=True)
        ):
            return group

        parents = cmds.listRelatives(
            group,
            parent=True,
            fullPath=True,
        ) or []
        group = parents[0] if parents else None

    return None


def _connect_control_visibility(controls, driven_node, source):
    """Connect visibility on each control's usable parent group."""
    connected_groups = set()
    for control in controls:
        parent_group = _get_visibility_group(control)
        if parent_group is None:
            cmds.warning(
                "Skipped visibility for '{}': no unlocked parent group found "
                "above '{}'.".format(
                    _short_name(driven_node),
                    _short_name(control),
                )
            )
            continue

        # Multiple joints may resolve to the same control group.
        if parent_group in connected_groups:
            continue
        if cmds.nodeType(parent_group) != "transform":
            warning = "Skipped visibility for '{}': '{}' is not a transform group.".format(
                _short_name(driven_node),
                _short_name(parent_group),
            )
            cmds.warning(warning)
            continue

        # Drive only the group transform, never the NURBS shape's visibility.
        visibility_plug = "{}.visibility".format(parent_group)
        cmds.connectAttr(
            source,
            visibility_plug,
            force=True,
        )
        connected_groups.add(parent_group)


def _get_selected_rk_joints(selected_items):
    """Find RK joints explicitly selected or below selected joint/group nodes."""
    joints = []
    for item in selected_items:
        if cmds.nodeType(item) == "joint":
            joints.append(item)

        joints.extend(
            cmds.listRelatives(
                item,
                allDescendents=True,
                type="joint",
                fullPath=True,
            )
            or []
        )

    joints = list(dict.fromkeys(joints))
    return [
        joint
        for joint in joints
        if _replace_rk_with(_short_name(joint), "IK") is not None
    ]


def create_rk_joint_constraints():
    """Constrain selected RK joints to matching IK and FK joints."""
    # The switch control is the final selected item; earlier items are joint roots.
    selection = cmds.ls(selection=True, long=True) or []
    if len(selection) < 2:
        cmds.warning(
            "Select one or more RK joints, followed by the IK/FK switch control."
        )
        return None

    switch_control = selection[-1]
    selected_rk = selection[:-1]
    if cmds.nodeType(switch_control) == "joint":
        cmds.warning("The final selection must be the IK/FK switch control.")
        return None

    rk_joints = _get_selected_rk_joints(selected_rk)
    if not rk_joints:
        cmds.warning(
            "No RK joints were found in the selected joints/groups before "
            "the switch control."
        )
        return None

    joints_by_name = {}
    for joint in cmds.ls(type="joint", long=True) or []:
        # Retain duplicates so ambiguous short names are reported, not guessed.
        joints_by_name.setdefault(_short_name(joint), []).append(joint)

    created = []
    missing = []
    reverse_nodes = {}
    fk_visibility_attributes = set()

    for rk_joint in rk_joints:
        rk_name = _short_name(rk_joint)
        ik_name = _replace_rk_with(rk_name, "IK")
        fk_name = _replace_rk_with(rk_name, "FK")

        if ik_name is None:
            missing.append("{} (no RK token)".format(rk_name))
            continue

        ik_matches = joints_by_name.get(ik_name, [])
        fk_matches = joints_by_name.get(fk_name, [])

        if len(ik_matches) != 1:
            missing.append(
                "{} (missing IK: {})".format(rk_name, ik_name)
                if not ik_matches
                else "{} (ambiguous IK: {})".format(rk_name, ik_name)
            )
            continue
        if len(fk_matches) != 1:
            missing.append(
                "{} (missing FK: {})".format(rk_name, fk_name)
                if not fk_matches
                else "{} (ambiguous FK: {})".format(rk_name, fk_name)
            )
            continue

        ik_joint = ik_matches[0]
        fk_joint = fk_matches[0]
        # Capture visibility drivers before the new constraints alter the RK graph.
        ik_controls = _find_joint_controls(ik_joint)
        rk_controls = _find_joint_controls(rk_joint)
        attribute_name = _switch_attribute_name(rk_name)

        if not _ensure_float_attribute(switch_control, attribute_name):
            continue

        parent_constraint = cmds.parentConstraint(
            ik_joint,
            fk_joint,
            rk_joint,
            maintainOffset=False,
        )[0]
        scale_constraint = cmds.scaleConstraint(
            ik_joint,
            fk_joint,
            rk_joint,
            maintainOffset=False,
        )[0]

        parent_aliases = cmds.parentConstraint(
            parent_constraint,
            query=True,
            weightAliasList=True,
        )
        scale_aliases = cmds.scaleConstraint(
            scale_constraint,
            query=True,
            weightAliasList=True,
        )

        # Constraint target order is IK first and FK second.
        if len(parent_aliases) < 2 or len(scale_aliases) < 2:
            cmds.warning(
                "Constraint weight aliases were not found for {}.".format(rk_name)
            )
            continue

        switch_attribute = "{}.{}".format(switch_control, attribute_name)
        reverse_node = reverse_nodes.get(attribute_name)
        if reverse_node is None:
            # Reuse one inverse node for every joint sharing this switch attribute.
            reverse_node = cmds.createNode(
                "reverse",
                name="{}_IKFK_reverse".format(attribute_name),
            )
            reverse_nodes[attribute_name] = reverse_node
            cmds.connectAttr(
                switch_attribute,
                "{}.inputX".format(reverse_node),
                force=True,
            )

        reverse_output = "{}.outputX".format(reverse_node)

        # IK is visible at 0; FK and RK groups are visible at 1.
        _connect_control_visibility(ik_controls, ik_joint, reverse_output)
        _connect_control_visibility(rk_controls, rk_joint, switch_attribute)
        if attribute_name not in fk_visibility_attributes:
            fk_group = _find_fk_control_group(attribute_name)
            if fk_group:
                visibility_plug = "{}.visibility".format(fk_group)
                if cmds.getAttr(visibility_plug, lock=True):
                    cmds.warning(
                        "FK control group visibility is locked: '{}'.".format(
                            fk_group
                        )
                    )
                else:
                    cmds.connectAttr(
                        switch_attribute,
                        visibility_plug,
                        force=True,
                    )
            fk_visibility_attributes.add(attribute_name)

        # 0.0 selects IK, 1.0 selects FK, and intermediate values blend.
        cmds.connectAttr(
            reverse_output,
            "{}.{}".format(parent_constraint, parent_aliases[0]),
            force=True,
        )
        cmds.connectAttr(
            switch_attribute,
            "{}.{}".format(parent_constraint, parent_aliases[1]),
            force=True,
        )
        cmds.connectAttr(
            reverse_output,
            "{}.{}".format(scale_constraint, scale_aliases[0]),
            force=True,
        )
        cmds.connectAttr(
            switch_attribute,
            "{}.{}".format(scale_constraint, scale_aliases[1]),
            force=True,
        )

        created.append((rk_joint, parent_constraint, scale_constraint))

    if created:
        cmds.select(rk_joints, replace=True)
        print(
            "Created {} RK joint constraint pair(s) on '{}'.".format(
                len(created),
                _short_name(switch_control),
            )
        )
    if missing:
        cmds.warning("Skipped missing/invalid joints: {}".format(", ".join(missing)))

    return created


# Run immediately when this file is executed in Maya.
create_rk_joint_constraints()
