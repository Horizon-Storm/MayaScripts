
import maya.cmds as cmds
import maya.mel as mel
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


def get_ngskin_layers(skin):
    if not mel.eval('exists "ngst2Layers"'):
        return None

    try:
        from ngSkinTools2 import api as ngst_api
    except ImportError as error:
        raise RuntimeError(
            "ngSkinTools is loaded, but its Python API could not be imported: "
            "{}".format(error)
        )

    layers = ngst_api.Layers(skin)
    return layers if layers.is_enabled() else None


def get_ngskin_influences(skin, layers):
    skin_influences = cmds.skinCluster(
        skin, query=True, influence=True
    ) or []
    layer_influences = layers.list_influences()
    result = {}
    used_indices = set()

    for joint in skin_influences:
        long_names = cmds.ls(joint, long=True) or []
        exact_matches = [
            influence for influence in layer_influences
            if joint in (influence.path, influence.name)
            or any(
                name in (influence.path, influence.name)
                for name in long_names
            )
        ]
        matches = exact_matches

        if not matches:
            joint_leaf = joint.rsplit("|", 1)[-1]
            matches = [
                influence for influence in layer_influences
                if joint_leaf in [
                    name.rsplit("|", 1)[-1]
                    for name in (influence.path, influence.name)
                    if name
                ]
            ]

        if len(matches) != 1:
            raise RuntimeError(
                "Could not uniquely match skinCluster influence '{}' to "
                "ngSkinTools influences.".format(joint)
            )

        logical_index = matches[0].logicalIndex
        if logical_index is None or logical_index in used_indices:
            raise RuntimeError(
                "ngSkinTools returned an invalid or duplicate influence "
                "index for '{}'.".format(joint)
            )
        used_indices.add(logical_index)
        result[joint] = matches[0]

    return result


def get_layer_weight_buffer(layer, influence_index, vertex_count):
    weights = layer.get_weights(influence_index)
    if not weights:
        return [0.0] * vertex_count
    if len(weights) != vertex_count:
        raise RuntimeError(
            "ngSkinTools returned {} weights; expected {} vertices."
            .format(len(weights), vertex_count)
        )
    return [float(weight) for weight in weights]


def apply_ngskin_layer_weights(
    layer, influence_map, transfer_data, vertex_count
):
    expected_by_vertex = {}
    for vertex, weights in transfer_data:
        vertex_index = int(vertex.rsplit("[", 1)[1][:-1])
        expected_by_vertex[vertex_index] = {
            influence_map[joint].logicalIndex: weight
            for joint, weight in weights
        }

    updated_buffers = {}
    for influence in influence_map.values():
        influence_index = influence.logicalIndex
        if influence_index not in updated_buffers:
            updated_buffers[influence_index] = get_layer_weight_buffer(
                layer, influence_index, vertex_count
            )

    changed_buffers = []
    for influence_index, buffer in updated_buffers.items():
        updated = list(buffer)
        for vertex_index, expected_weights in expected_by_vertex.items():
            if vertex_index >= vertex_count:
                raise RuntimeError(
                    "Vertex index {} is outside the ngSkinTools weight buffer."
                    .format(vertex_index)
                )
            updated[vertex_index] = expected_weights.get(influence_index, 0.0)

        if any(
            abs(updated[index] - buffer[index]) > 0.000001
            for index in expected_by_vertex
        ):
            layer.set_weights(influence_index, updated)
            changed_buffers.append(influence_index)

    for influence_index in updated_buffers:
        actual = get_layer_weight_buffer(layer, influence_index, vertex_count)
        for vertex_index, expected_weights in expected_by_vertex.items():
            expected = expected_weights.get(influence_index, 0.0)
            if abs(actual[vertex_index] - expected) > 0.0001:
                raise RuntimeError(
                    "ngSkinTools did not store the expected weight for "
                    "influence index {} on vertex {}. Expected: {:.6f}; "
                    "found: {:.6f}."
                    .format(
                        influence_index,
                        vertex_index,
                        expected,
                        actual[vertex_index]
                    )
                )

    return len(changed_buffers)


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

        ng_layers = get_ngskin_layers(skin)
        ng_layer_data = None

        if ng_layers:
            ng_layer = ng_layers.current_layer()
            if not ng_layer:
                raise RuntimeError(
                    "ngSkinTools layers are enabled, but there is no active "
                    "layer. Select a layer in ngSkinTools and try again."
                )

            influences = get_ngskin_influences(skin, ng_layers)
            vertex_count = int(cmds.polyEvaluate(mesh, vertex=True))
            weight_buffers = {
                joint: get_layer_weight_buffer(
                    ng_layer, influence.logicalIndex, vertex_count
                )
                for joint, influence in influences.items()
            }

            weights = []
            for vertex in vertices:
                vertex_index = int(vertex.rsplit("[", 1)[1][:-1])
                vertex_weights = {
                    joint: buffer[vertex_index]
                    for joint, buffer in weight_buffers.items()
                    if buffer[vertex_index] > 0.000001
                }
                weights.append(vertex_weights)

            ng_layer_data = {
                "id": ng_layer.id,
                "name": ng_layer.name
            }
        else:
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
            "influences": influences,
            "ng_layer": ng_layer_data
        }

        source_storage = (
            "ngSkinTools layer '{}'".format(ng_layer_data["name"])
            if ng_layer_data
            else "base skinCluster"
        )
        cmds.text(
            "sourceStatus",
            edit=True,
            label="Source cached: Leg {} ({} vertices, {})".format(
                source_leg, len(vertices), source_storage
            ),
            backgroundColor=(0.2, 0.4, 0.2)
        )

        print("Cached source leg:", source_leg, "on", source_storage)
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
        source_ng_layer = SOURCE_DATA.get("ng_layer")
        ng_layers = get_ngskin_layers(skin)
        ng_layer = None
        ng_influences = None

        if source_ng_layer:
            if not ng_layers:
                raise RuntimeError(
                    "The source was captured from ngSkinTools layer '{}', "
                    "but ngSkinTools layers are no longer enabled."
                    .format(source_ng_layer["name"])
                )
            ng_layer = next(
                (
                    layer for layer in ng_layers.list()
                    if layer.id == source_ng_layer["id"]
                ),
                None
            )
            if not ng_layer:
                raise RuntimeError(
                    "The source ngSkinTools layer '{}' no longer exists."
                    .format(source_ng_layer["name"])
                )
            ng_influences = get_ngskin_influences(skin, ng_layers)
        elif ng_layers:
            raise RuntimeError(
                "ngSkinTools layers are enabled now, but the source was "
                "captured from the base skinCluster. Re-capture the source "
                "with the intended ngSkinTools layer selected."
            )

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
            if ng_layer:
                vertex_count = int(cmds.polyEvaluate(target_mesh, vertex=True))
                apply_ngskin_layer_weights(
                    ng_layer,
                    ng_influences,
                    transfer_data,
                    vertex_count
                )
            else:
                for vertex, weights in transfer_data:
                    cmds.skinPercent(
                        skin,
                        vertex,
                        transformValue=weights,
                        zeroRemainingInfluences=True,
                        normalize=True
                    )
                for vertex, weights in transfer_data:
                    for joint, expected_weight in weights:
                        actual_weight = cmds.skinPercent(
                            skin, vertex, query=True, transform=joint
                        )
                        if abs(float(actual_weight) - expected_weight) > 0.0001:
                            raise RuntimeError(
                                "Maya did not store the expected weight for "
                                "'{}' on '{}'. Expected: {:.6f}; found: {:.6f}. "
                                "The transfer may be partially applied; undo in "
                                "Maya if needed."
                                .format(
                                    joint,
                                    vertex,
                                    expected_weight,
                                    float(actual_weight)
                                )
                            )
        except Exception:
            cmds.undoInfo(closeChunk=True)
            raise
        else:
            cmds.undoInfo(closeChunk=True)

        transferred_joints = {
            joint
            for _, weights in transfer_data
            for joint, _ in weights
        }
        destination_storage = (
            "ngSkinTools layer '{}'".format(ng_layer.name)
            if ng_layer
            else "base skinCluster"
        )

        print(
            "Transferred and verified Leg {} to Leg {} ({} vertices, "
            "{} joints, {}).".format(
                source_leg,
                target_leg,
                len(target_vertices),
                len(transferred_joints),
                destination_storage
            )
        )

        cmds.text(
            "sourceStatus",
            edit=True,
            label="Verified: {} vertices, {} joints, {}".format(
                len(target_vertices), len(transferred_joints),
                destination_storage
            ),
            backgroundColor=(0.2, 0.4, 0.2)
        )

        cmds.inViewMessage(
            amg="Multi-Leg weights transferred and verified on {}!".format(
                destination_storage
            ),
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
