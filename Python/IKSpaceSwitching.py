# Space Switching creation tool for rigging in Maya.
#
# Select the NURBS curve controls or group controls that define the spaces,
# followed by the group or curve object that will be switched. Run the script,
# then enter an enum name for each selected space control.
#
# The control curve inside the target group receives a "follow" enum attribute.
# If the target itself is a curve, that curve receives the attribute. Each
# space gets parent and scale constraints, and set-driven keys make the selected
# space weight 1 and all others 0. The keys use linear tangents for instant
# switching.

#Recommended order: Transform, COG, World (geo grp), Clav or FK joint(body connection), Pull Vector(if applicable), Final object.

import maya.cmds as cmds


FOLLOW_ATTRIBUTE = "follow"


def _selection_is_curve_transform(item):
    """Return True when a transform directly owns one or more NURBS curves."""
    # Maya stores a NURBS curve on a shape node below a transform.
    # Reject joints and other transforms that do not directly own curve shapes.
    if cmds.nodeType(item) != "transform":
        return False

    # Return the curve shape children attached to this transform.
    curves = cmds.listRelatives(
        item,
        shapes=True,
        type="nurbsCurve",
        fullPath=True,
    ) or []
    return bool(curves)


def _selection_is_valid_space_transform(item):
    """Return True for a group or NURBS curve that can define a space."""
    # Empty transforms/groups and NURBS curve transforms are both valid spaces.
    # Joints, meshes, and other node types are intentionally not accepted.
    return _is_group_transform(item) or _selection_is_curve_transform(item)


def _get_attribute_curve(target):
    """Return the control curve that should own the follow attribute."""
    # If the target is itself a NURBS curve transform, use it directly.
    if _selection_is_curve_transform(target):
        return target

    # Check direct children first because "just inside" means they sit directly
    # below the selected base control group.
    direct_children = cmds.listRelatives(
        target,
        children=True,
        type="transform",
        fullPath=True,
    ) or []
    direct_curves = [
        child for child in direct_children
        if _selection_is_curve_transform(child)
    ]

    if len(direct_curves) == 1:
        return direct_curves[0]

    # If a direct match is ambiguous or missing, search descendants once.
    # This fallback supports a simple nested control hierarchy.
    descendant_curves = cmds.listRelatives(
        target,
        allDescendents=True,
        type="nurbsCurve",
        fullPath=True,
    ) or []

    descendant_transforms = []
    for curve in descendant_curves:
        parent = cmds.listRelatives(curve, parent=True, fullPath=True) or []
        if parent:
            descendant_transforms.append(parent[0])

    descendant_transforms = list(dict.fromkeys(descendant_transforms))
    if len(descendant_transforms) == 1:
        return descendant_transforms[0]

    if len(direct_curves) > 1:
        cmds.warning(
            "The target group has more than one direct NURBS curve control."
        )
    elif len(descendant_transforms) > 1:
        cmds.warning(
            "The target group contains more than one NURBS curve control."
        )
    else:
        cmds.warning(
            "The target group has no NURBS curve control inside it."
        )
    return None


def _as_curve_transform(item):
    """Convert a selected NURBS curve shape to its parent transform."""
    # A curve shape is not the control's usable transform, so get its parent.
    if cmds.nodeType(item) == "nurbsCurve":
        parent = cmds.listRelatives(item, parent=True, fullPath=True) or []
        if parent:
            return parent[0]
    # Groups and already-converted control transforms can be returned unchanged.
    return item


def _is_group_transform(item):
    """Return True for a transform that is not a joint or NURBS curve control."""
    # Groups and empty transform objects do not have shape nodes.
    # This check also prevents a curve control from being mistaken for a target.
    if cmds.nodeType(item) != "transform":
        return False
    # Any shape means this is not an ordinary group target.
    if cmds.listRelatives(
        item,
        shapes=True,
        fullPath=True,
    ):
        return False
    return True


def _get_space_names(space_controls):
    """Prompt once per space control and return unique, non-empty names."""
    # Store the enum labels in the same order as the selected space controls.
    names = []

    # Ask for one name at a time so Maya can associate labels with controls.
    for control in space_controls:
        # Use the short name instead of a full DAG path in the prompt.
        short_name = control.rsplit("|", 1)[-1]
        result = cmds.promptDialog(
            title="Space Switch",
            message="Name for space:\n{}".format(short_name),
            text=short_name,
            button=["OK", "Cancel"],
            defaultButton="OK",
            cancelButton="Cancel",
            dismissString="Cancel",
        )

        # Cancel the entire operation if the user dismisses any prompt.
        if result == "Cancel":
            return None

        # Remove accidental spaces around the entered enum name.
        name = cmds.promptDialog(query=True, text=True).strip()
        if not name:
            cmds.warning("Space names cannot be empty. Space switching cancelled.")
            return None
        # Enum indices depend on unique names, so duplicate labels are rejected.
        if name in names:
            cmds.warning(
                "Space name '{}' was used more than once. "
                "Space switching cancelled.".format(name)
            )
            return None

        names.append(name)

    return names


def _ensure_follow_enum(target, names):
    """Create or update the target follow enum attribute."""
    # Maya enum names are stored as colon-separated labels.
    enum_name = ":".join(names)
    attr = "{}.{}".format(target, FOLLOW_ATTRIBUTE)

    # Reuse an existing enum attribute instead of creating a duplicate.
    if cmds.attributeQuery(FOLLOW_ATTRIBUTE, node=target, exists=True):
        # A follow attribute with a different type cannot safely drive constraints.
        if cmds.getAttr(attr, type=True) != "enum":
            cmds.warning(
                "The target already has a non-enum attribute named 'follow'. "
                "Space switching cancelled."
            )
            return False

        # Replace its enum labels with the names for this space setup.
        cmds.addAttr(
            attr,
            edit=True,
            enumName=enum_name,
        )
    else:
        # Create a keyable enum on the target group or curve transform.
        cmds.addAttr(
            target,
            longName=FOLLOW_ATTRIBUTE,
            niceName="Follow",
            attributeType="enum",
            enumName=enum_name,
            keyable=True,
        )

    return True


def create_ik_space_switch():
    """Create parent/scale constraints and linear driven keys for a space switch."""
    # Read the full DAG paths so duplicate names and nested objects remain clear.
    selection = cmds.ls(selection=True, long=True) or []
    # At least one space control and one target are required.
    if len(selection) < 2:
        cmds.warning(
            "Select at least one group or NURBS curve space control and "
            "one target group or curve."
        )
        return None

    # Normalize selected shapes to their parent transforms and remove duplicates.
    normalized = []
    for item in selection:
        normalized.append(_as_curve_transform(item))
    normalized = list(dict.fromkeys(normalized))

    # The last selected object is always the target being space switched.
    target = normalized[-1]
    # Every preceding object supplies a possible world position and orientation.
    space_controls = normalized[:-1]

    # Confirm that each possible space is a group or NURBS curve control.
    # A world group is therefore valid and can act as the world-space target.
    for control in space_controls:
        if not _selection_is_valid_space_transform(control):
            cmds.warning(
                "Only groups and NURBS curve controls may be selected "
                "as space controls."
            )
            return None

    # Only a group/empty transform or curve transform can receive the constraints.
    if not (_is_group_transform(target) or _selection_is_curve_transform(target)):
        cmds.warning(
            "The final selection must be a group or NURBS curve object."
        )
        return None

    # Add follow to the curve control inside the base control group.
    # Keep the target separate because parent and scale constraints should
    # continue to drive the selected group or curve itself.
    attribute_target = _get_attribute_curve(target)
    if attribute_target is None:
        return None

    # Names determine both enum indices and the order of the constraints.
    names = _get_space_names(space_controls)
    if names is None:
        return None

    # Create or safely update follow before adding constraints and driven keys.
    if not _ensure_follow_enum(attribute_target, names):
        return None

    # Keep both lists aligned by index: constraint 0 belongs to space 0, etc.
    parent_constraints = []
    scale_constraints = []

    # Constrain the target to every selected space control at once.
    for control in space_controls:
        # Parent constraint copies translation and rotation with an offset.
        parent_constraint = cmds.parentConstraint(
            control,
            target,
            maintainOffset=True,
        )
        # Scale constraint preserves the target's scale relationship separately.
        scale_constraint = cmds.scaleConstraint(
            control,
            target,
            maintainOffset=True,
        )
        parent_constraints.extend(parent_constraint)
        scale_constraints.extend(scale_constraint)

    # Build the complete Maya attribute path used as the set-driven-key driver.
    # The driver belongs to the curve inside the base control group.
    driver = "{}.{}".format(attribute_target, FOLLOW_ATTRIBUTE)

    # Create keys for each constraint weight so only one space has weight 1.
    for weight_index, parent_constraint in enumerate(parent_constraints):
        # Maya names constraint weights as w0, w1, w2, and so on.
        parent_weight = "{}.w{}".format(parent_constraint, weight_index)
        scale_weight = "{}.w{}".format(
            scale_constraints[weight_index],
            weight_index,
        )

        # Set every state explicitly. One weight is 1 and the rest are 0.
        for enum_index in range(len(space_controls)):
            # The matching enum index activates this constraint.
            parent_value = 1.0 if enum_index == weight_index else 0.0
            scale_value = 1.0 if enum_index == weight_index else 0.0

            # Add a driven key for the parent constraint weight.
            cmds.setDrivenKeyframe(
                parent_weight,
                currentDriver=driver,
                driverValue=enum_index,
                value=parent_value,
            )
            # Add a matching driven key for the scale constraint weight.
            cmds.setDrivenKeyframe(
                scale_weight,
                currentDriver=driver,
                driverValue=enum_index,
                value=scale_value,
            )

        # Linear tangents prevent blending between enum states.
        cmds.keyTangent(
            parent_weight,
            edit=True,
            itt="linear",
            ott="linear",
        )
        cmds.keyTangent(
            scale_weight,
            edit=True,
            itt="linear",
            ott="linear",
        )

    # Return the follow enum to the first space after setup.
    cmds.setAttr(driver, 0)
    # Reselect the space objects so setup can continue on this joint's spaces.
    cmds.select(space_controls, replace=True)

    # Confirm success and report the generated setup in the Script Editor.
    print(
        "Created IK space switching on '{}' with {} space(s): {}".format(
            target,
            len(space_controls),
            ", ".join(names),
        )
    )

    # Return useful Maya node names for callers that import this script.
    return {
        "target": target,
        "attribute_target": attribute_target,
        "spaces": names,
        "parent_constraints": parent_constraints,
        "scale_constraints": scale_constraints,
    }


# Run immediately when the script is executed in Maya.
create_ik_space_switch()