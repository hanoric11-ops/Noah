"""Packaging and geometry checks for the default, offline Aurora avatar."""
import json
from pathlib import Path
import struct
from urllib.request import urlopen

from noah.ui.avatar_lib import Web3DAssetServer, builtin_model_path, builtin_preview_path
from scripts.build_aurora_avatar import build


def read_glb(data):
    assert struct.unpack_from('<4sII', data) == (b'glTF', 2, len(data))
    length, kind = struct.unpack_from('<I4s', data, 12)
    assert kind == b'JSON'
    doc = json.loads(data[20:20 + length])
    size, kind = struct.unpack_from('<I4s', data, 20 + length)
    assert kind == b'BIN\0' and size == doc['buffers'][0]['byteLength']
    assert 28 + length + size == len(data)
    return doc


def test_default_avatar_is_local_multi_part_animated_geometry(tmp_path):
    model = builtin_model_path('android')
    assert model is not None and model.name == 'aurora-companion.glb'
    preview = builtin_preview_path('android')
    assert preview is not None and preview.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
    data = model.read_bytes()
    doc = read_glb(data)
    assert len(data) < 2 * 1024 * 1024
    assert not any('uri' in v for v in doc['images'] + doc['buffers'])
    nodes = {node.get('name') for node in doc['nodes']}
    assert {'AuroraHead', 'AuroraEyeLeft', 'AuroraEyeRight', 'AuroraCoreLight', 'AuroraArmRight'} <= nodes
    assert {'Idle', 'Wave', 'Bow', 'Sleep', 'Walk'} <= {c['name'] for c in doc['animations']}
    assert len(doc['meshes']) > 25
    by_name = {node['name']: node for node in doc['nodes']}
    assert all('mesh' not in by_name[key] and not by_name[key].get('children')
               for key in ('AuroraEyeLeft', 'AuroraEyeRight'))
    visor = doc['meshes'][by_name['AuroraVisor']['mesh']]['primitives'][0]
    glass = doc['materials'][visor['material']]
    assert 'TEXCOORD_0' in visor['attributes'] and 'emissiveTexture' in glass
    assert glass['emissiveTexture']['texCoord'] == 1 and 'TEXCOORD_1' in visor['attributes']
    phosphor = doc['textures'][glass['emissiveTexture']['index']]
    assert doc['samplers'][phosphor['sampler']] == {'wrapS': 33071, 'wrapT': 33071}
    assert glass['extras'] == {'eyeDisplay': 'aurora-single-curve-v1'}
    bounds = doc['accessors'][visor['attributes']['POSITION']]
    assert 0 < bounds['max'][2] - bounds['min'][2] < .035
    assert any('crown panel seam' in name for name in nodes)
    assert any('grille slot' in name for name in nodes)
    for mesh in doc['meshes']:
        for part in mesh['primitives']:
            assert {'POSITION', 'NORMAL'} <= part['attributes'].keys()
            material = doc['materials'][part['material']]
            if 'metallicRoughnessTexture' in material.get('pbrMetallicRoughness', {}):
                assert 'TEXCOORD_0' in part['attributes'], mesh['name']
            assert doc['accessors'][part['indices']]['count'] % 3 == 0
    output = tmp_path / 'generated.glb'
    build(output)
    regenerated = read_glb(output.read_bytes())
    assert [mesh['name'] for mesh in regenerated['meshes']] == [mesh['name'] for mesh in doc['meshes']]
    assert regenerated['bufferViews'] == doc['bufferViews']


def test_avatar_asset_server_delivers_the_new_and_legacy_models(tmp_path):
    model = builtin_model_path('android')
    assert model is not None
    server = Web3DAssetServer(models_root=Path(tmp_path))
    try:
        assert server.start() > 0
        url = server.model_url_for_path(model)
        assert url.endswith('/builtin-models/aurora-companion.glb')
        with urlopen(url, timeout=5) as response:
            assert response.read() == model.read_bytes()
        with urlopen(server.base_url() + '/builtin-models/robot-expressive.glb', timeout=5) as response:
            assert response.read(4) == b'glTF'
    finally:
        server.stop()


def test_aurora_motion_keeps_shoulders_outward_and_coordinates_body():
    data = builtin_model_path('android').read_bytes()
    doc = read_glb(data)
    bin_start = 28 + struct.unpack_from('<I', data, 12)[0]
    clips = {clip['name']: clip for clip in doc['animations']}
    for name in ('Wave', 'Present', 'Walk', 'Sit', 'Sleep', 'Bow', 'Dance', 'Yes', 'No', 'Think', 'Look_around'):
        clip = clips[name]
        tracks = set()
        for channel in clip['channels']:
            node = doc['nodes'][channel['target']['node']]
            tracks.add(node['name'])
            if not node['name'].startswith('AuroraArm'):
                continue
            sign = -1 if node['name'].endswith('Left') else 1
            output = doc['accessors'][clip['samplers'][channel['sampler']]['output']]
            view = doc['bufferViews'][output['bufferView']]
            start = bin_start + view.get('byteOffset', 0) + output.get('byteOffset', 0)
            rotations = [struct.unpack_from('<4f', data, start+16*i) for i in range(output['count'])]
            if name in ('Sit', 'Sleep'):
                assert rotations[-2] == rotations[-1]
            else:
                assert rotations[0] == rotations[-1]
            assert all(.134 <= sign*z <= .645 and w > 0 for _, _, z, w in rotations)
        assert {'AuroraChassis', 'AuroraHead'} <= tracks
        if name in ('Wave', 'Walk', 'Sit', 'Sleep', 'Bow', 'Dance'):
            assert {'AuroraHover', 'AuroraArmLeft', 'AuroraArmRight'} <= tracks


def test_aurora_review_routes_only_expose_review_assets():
    from scripts.preview_aurora_avatar import asset_path

    assert asset_path('/').name == 'aurora_review.html'
    assert asset_path('/reference.png').name == 'companion.png'
    assert asset_path('/viewer/index.html').name == 'index.html'
    assert asset_path('/builtin-models/aurora-companion.glb?v=review') == builtin_model_path('android')
    for path in ('/viewer/', '/viewer/%2e%2e/avatar.py', '/.git/config',
                 '/builtin-models/../scene.js', '/viewer/%2Fetc/passwd'):
        assert asset_path(path) is None
