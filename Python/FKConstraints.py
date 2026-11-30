"""
FK Control-to-Joint Constraints

How to use in Maya:
1. Make sure each FK control matches its joint name, using the project's
   convention: replace "Jnt" in the joint name with "Ctrl".
   For example, arm_L_Jnt is driven by arm_L_Ctrl.
2. Select the joints to constrain, a root joint, or a group that contains them.
   The matching controls can be anywhere in the scene; they do not need to be
   selected.
3. Run this script in Maya's Python environment.

The matching FK control drives each joint's translation, rotation, and scale.
Maintain-offset is enabled. Joints without exactly one matching control, or
with an existing parent/scale constraint, are skipped and reported.
"""

import maya.cmds as cmds


def constrain_selected_joints():
    """Constrain selected joints and their descendants to matching FK controls."""
    # Read the current selection with full DAG paths to distinguish duplicate names.
    selected = cmds.ls(selection=True, long=True) or []
    joints = []

    # Include descendants when a joint or a containing group is selected.
    for item in selected:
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

    # A joint can appear more than once if both it and its parent group were selected.
    joints = list(dict.fromkeys(joints))
    if not joints:
        cmds.warning("Select one or more joints, or a group containing joints.")
        return None

    # Index actual transform controls; Maya's transform type query can also return
    # joints, which must never be treated as their own controls.
    controls_by_name = {}
    for control in cmds.ls(type="transform", long=True) or []:
        if cmds.nodeType(control) != "transform":
            continue
        control_name = control.rsplit("|", 1)[-1]
        controls_by_name.setdefault(control_name, []).append(control)

    created_constraints = []
    already_constrained = []
    missing_controls = []
    ambiguous_controls = []
    self_matches = []

    for joint in joints:
        # Derive the FK control name from the selected joint's name.
        joint_name = joint.rsplit("|", 1)[-1]
        control_name = joint_name.replace("Jnt", "Ctrl")
        controls = controls_by_name.get(control_name, [])

        # Also allow an exact-name control if the derived Ctrl name is absent.
        if not controls and control_name != joint_name:
            controls = controls_by_name.get(joint_name, [])

        if len(controls) != 1:
            if controls:
                ambiguous_controls.append(joint_name)
            else:
                missing_controls.append(
                    "{} (no matching control; expected {})".format(
                        joint_name,
                        control_name,
                    )
                )
            continue

        # Avoid adding a second set of constraints if this joint is already driven.
        if (
            cmds.listConnections(
                joint,
                source=True,
                destination=False,
                type="parentConstraint",
            )
            or cmds.listConnections(
                joint,
                source=True,
                destination=False,
                type="scaleConstraint",
            )
        ):
            already_constrained.append(joint_name)
            continue

        control = controls[0]
        if control == joint:
            self_matches.append(joint_name)
            continue

        # Drive the joint's position and rotation from its FK control.
        created_constraints.extend(
            cmds.parentConstraint(control, joint, maintainOffset=True)
        )
        # Match scale as well, preserving the current relationship between nodes.
        created_constraints.extend(
            cmds.scaleConstraint(control, joint, maintainOffset=True)
        )

    # Keep the processed joints selected and summarize successful constraints.
    if created_constraints:
        cmds.select(joints, replace=True)
        constrained_count = len(created_constraints) // 2
        print(
            "Created FK constraints for {} joint(s).".format(constrained_count)
        )
    # Report each skip reason independently so the lists are easy to scan.
    if already_constrained:
        cmds.warning(
            "Skipped (already constrained): {}".format(
                ", ".join(already_constrained)
            )
        )
    if missing_controls:
        cmds.warning(
            "Skipped (missing controls): {}".format(", ".join(missing_controls))
        )
    if ambiguous_controls:
        cmds.warning(
            "Skipped (ambiguous controls): {}".format(", ".join(ambiguous_controls))
        )
    if self_matches:
        cmds.warning(
            "Skipped (control matched the joint itself): {}".format(
                ", ".join(self_matches)
            )
        )

    return created_constraints


# Run immediately when the script is executed in Maya.
constrain_selected_joints()