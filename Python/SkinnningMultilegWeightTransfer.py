
import maya.cmds as cmds
import re

SOURCE_DATA = {}
WINDOW = "MultiLegWeightTransfer"

def get_skin_cluster(mesh):
    shapes = cmds.listRelatives(mesh, shapes=True, noIntermediate=True) or []
    for shape in shapes:
        history = cmds.listHistory(shape, pruneDagObjects=True) or []
        clusters = cmds.ls(history, type="skinCluster") or []
        if clusters:
            return clusters[0]
    return None


def get_selected_vertices():
    selection = cmds.ls(selection=True, flatten=True) or []
    if not selection:
        raise RuntimeError("Select the leg faces first.")

    vertices = cmds.polyListComponentConversion(
        selection, toVertex=True
    )
    vertices = cmds.ls(vertices, flatten=True) or []
    vertices = sorted(set(vertices), key=lambda x: int(x.rsplit("[", 1)[1][:-1]))

    if not vertices:
        raise RuntimeError("No vertices found in selection.")

    return vertices


def get_selected_faces():
    selection = cmds.ls(selection=True, flatten=True) or []
    if not selection:
        raise RuntimeError("Select the leg faces first.")

    faces = cmds.polyListComponentConversion(selection, toFace=True)
    return cmds.ls(faces, flatten=True) or []


def remap_joint_name(name, source_leg, target_leg):
    source = str(source_leg).zfill(2)
    target = str(target_leg).zfill(2)
    source_values = (source, str(source_leg))

    for source_value in dict.fromkeys(source_values):
        pattern = (
            r"(?i)(Leg[_\-\s]*)"
            + re.escape(source_value)
            + r"(?=[^0-9]|$)"
        )

        if re.search(pattern, name):
            return re.sub(
                pattern,
                lambda match: match.group(1) + target,
                name,
                count=1
            )

    return name


def is_leg_joint(name, leg):
    leg_value = str(leg).zfill(2)
    leg_unpadded = str(leg)
    pattern = (
        r"(?i)Leg[_\-\s]*(?:"
        + re.escape(leg_value)
        + r"|"
        + re.escape(leg_unpadded)
        + r")(?=[^0-9]|$)"
    )
    return re.search(pattern, name) is not None


def capture_source(*args):
    global SOURCE_DATA

    try:
        source_leg = cmds.intField("sourceLeg", query=True, value=True)
        vertices = get_selected_vertices()
        faces = get_selected_faces()

        mesh = vertices[0].split(".")[0]
        skin = get_skin_cluster(mesh)

        if not skin:
            raise RuntimeError("Could not find the existing skinCluster.")

        influences = cmds.skinCluster(
            skin, query=True, influence=True
        ) or []

        weights = []

        for vertex in vertices:
            vertex_weights = {}

            for joint in influences:
                value = cmds.skinPercent(
                    skin, vertex, query=True, transform=joint
                )
                if value > 0.000001:
                    vertex_weights[joint] = value

            weights.append(vertex_weights)

        SOURCE_DATA = {
            "mesh": mesh,
            "skin": skin,
            "leg": source_leg,
            "vertices": vertices,
            "faces": faces,
            "weights": weights,
            "influences": influences
        }

        cmds.text(
            "sourceStatus",
            edit=True,
            label="Source stored: Leg {} ({} vertices)".format(
                source_leg, len(vertices)
            ),
            backgroundColor=(0.2, 0.4, 0.2)
        )

        print("Stored source leg:", source_leg)
        print("Source vertices:", len(vertices))

    except Exception as error:
        cmds.warning(str(error))
        cmds.confirmDialog(
            title="Source capture failed",
            message=str(error),
            button=["OK"]
        )


def transfer_weights(*args):
    global SOURCE_DATA

    try:
        if not SOURCE_DATA:
            raise RuntimeError("Set a source leg first.")

        target_leg = cmds.intField(
            "targetLeg", query=True, value=True
        )

        target_vertices = get_selected_vertices()
        target_faces = get_selected_faces()
        overlapping_faces = set(target_faces).intersection(
            SOURCE_DATA["faces"]
        )
        if overlapping_faces:
            raise RuntimeError(
                "Destination face selection overlaps the source faces. "
                "Select the new leg faces and try again."
            )

        target_mesh = target_vertices[0].split(".")[0]
        target_skin = get_skin_cluster(target_mesh)

        if target_mesh != SOURCE_DATA["mesh"]:
            raise RuntimeError("Source and target must be on the same mesh.")

        if target_skin != SOURCE_DATA["skin"]:
            raise RuntimeError("The skinCluster does not match the source.")

        if len(target_vertices) != len(SOURCE_DATA["vertices"]):
            raise RuntimeError(
                "Vertex count mismatch! Source: {} Target: {}. "
                "Nothing was changed.".format(
                    len(SOURCE_DATA["vertices"]),
                    len(target_vertices)
                )
            )

        skin = SOURCE_DATA["skin"]
        source_leg = SOURCE_DATA["leg"]

        available = set(
            cmds.skinCluster(skin, query=True, influence=True) or []
        )

        # Build and validate all remapped weights before editing.
        transfer_data = []

        for index, target_vertex in enumerate(target_vertices):
            new_weights = []

            for source_joint, weight in SOURCE_DATA["weights"][index].items():
                target_joint = remap_joint_name(
                    source_joint, source_leg, target_leg
                )

                if is_leg_joint(source_joint, source_leg) and (
                    target_joint == source_joint
                ):
                    raise RuntimeError(
                        "Could not remap leg joint '{}' from Leg {} to Leg {}."
                        .format(source_joint, source_leg, target_leg)
                    )

                if target_joint not in available:
                    raise RuntimeError(
                        "Missing target joint: {}".format(target_joint)
                    )

                new_weights.append((target_joint, weight))

            transfer_data.append((target_vertex, new_weights))

        # Apply only after all destination joints have been validated.
        cmds.undoInfo(openChunk=True, chunkName="Multi-Leg Weight Transfer")

        try:
            for vertex, weights in transfer_data:
                cmds.skinPercent(
                    skin,
                    vertex,
                    transformValue=weights,
                    zeroRemainingInfluences=True,
                    normalize=True
                )
        finally:
            cmds.undoInfo(closeChunk=True)

        print(
            "Transferred Leg {} to Leg {} ({} vertices).".format(
                source_leg, target_leg, len(target_vertices)
            )
        )

        cmds.inViewMessage(
            amg="Multi-Leg weights transferred successfully!",
            pos="midCenter",
            fade=True
        )

    except Exception as error:
        cmds.warning(str(error))
        cmds.confirmDialog(
            title="Weight transfer failed",
            message=str(error),
            button=["OK"]
        )


def show_tool():
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW)

    cmds.window(
        WINDOW,
        title="Multi-Leg Weight Transfer",
        widthHeight=(520, 420),
        sizeable=True
    )

    cmds.columnLayout(
        adjustableColumn=True,
        rowSpacing=12,
        columnWidth=500,
        columnAttach=("both", 20)
    )

    cmds.text(
        label="Transfer Weights Between Multi-Legs",
        font="boldLabelFont",
        height=40
    )

    cmds.separator(height=5)

    cmds.text(label="SOURCE LEG")
    cmds.intField("sourceLeg", value=4, width=480)

    cmds.button(
        label="1. Set Source Leg (Select Faces First)",
        height=50,
        backgroundColor=(0.3, 0.45, 0.65),
        command=capture_source
    )

    cmds.text(
        "sourceStatus",
        label="No source stored",
        height=25
    )

    cmds.separator(height=8)

    cmds.text(label="DESTINATION LEG")
    cmds.intField("targetLeg", value=1, width=480)

    cmds.button(
        label="2. Transfer Weights (Select Target Faces)",
        height=55,
        backgroundColor=(0.3, 0.55, 0.35),
        command=transfer_weights
    )

    cmds.separator(height=8)

    cmds.text(
        label="Source remains stored until you set another source.",
        font="smallPlainLabelFont"
    )

    cmds.showWindow(WINDOW)


show_tool()
