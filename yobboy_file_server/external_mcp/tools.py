"""Only these operations are reachable by external clients. Paths are relative to the approved folder."""
from contextlib import contextmanager

from .. import cad_files
from ..drawio_documents import inspect_graph
from .cad import COMMANDS, run_model
from .scoped_files import FORMATS, anchored, checked, verify_handle

TEXT = {'type': 'string'}


def tool(suffix, name, description, props, required, *, read_only=True):
    schema = dict(name=name, description=description, annotations={'readOnlyHint': read_only},
                  inputSchema=dict(type='object', properties=props, required=required, additionalProperties=False))
    return name, (suffix, schema)


OPERATIONS = dict([tool(None, 'design_list', 'List immediate subdirectories and .drawio/.sc files. Omit path for the approved root.',
              {'path': TEXT}, []),
         tool('.drawio', 'drawio_read', 'Read editable XML, page nodes, edges and version.', {'path': TEXT}, ['path']),
         tool('.drawio', 'drawio_save', 'Save native XML. version must be new for creation or the version last read.',
              {'path': TEXT, 'version': TEXT, 'xml': TEXT}, ['path', 'version', 'xml'], read_only=False),
         tool('.sc', 'cad_inspect', 'Reopen a native design. Return parameters, feature timeline and measured geometry.',
              {'path': TEXT}, ['path']),
         tool('.sc', 'cad_apply', 'Save native parametric design. version=new to create; otherwise read the version first. '
              'Available commands (permitted params): ' + '; '.join(f'{c}({", ".join(sorted(keys))})' for c, keys in COMMANDS.items()),
              {'path': TEXT, 'version': TEXT, 'commands': {'type': 'array', 'minItems': 1, 'maxItems': 256,
               'items': {'type': 'object', 'properties': {'command': {'enum': list(COMMANDS)}, 'params': {'type': 'object'}},
                         'required': ['command', 'params']}}}, ['path', 'version', 'commands'], read_only=False)])
TOOLS = [schema for _, schema in OPERATIONS.values()]


@contextmanager
def approved_directory(path, guard):
    # Revalidate the approved folder identity after pinning the actual directory used for I/O.
    with anchored(path) as pinned:
        with guard():
            if pinned.resolve(strict=True) != path:
                raise ValueError('目录位置已变化')
        yield pinned


def listing(root, name, guard, check, formats):
    directory = check(name, directory=True)
    dirs, files = [], []
    with approved_directory(directory, guard) as pinned:
        for item in pinned.iterdir():
            is_dir = item.is_dir()
            if not is_dir and item.suffix.lower() not in formats:
                continue
            try:
                check((directory / item.name).relative_to(root).as_posix(), directory=is_dir)
            except (OSError, ValueError):
                continue
            (dirs if is_dir else files).append(item.name)
    return dict(directories=sorted(dirs), files=sorted(files))


def execute(name, args, guard, library_config=None):
    if not isinstance(name, str) or name not in OPERATIONS or not isinstance(args, dict):
        raise ValueError('未知工具或参数')
    suffix, desc = OPERATIONS[name]
    schema = desc['inputSchema']
    if set(args) - schema['properties'].keys() or not set(schema['required']) <= args.keys():
        raise ValueError('工具参数不正确')
    with guard() as (root, _):
        pass
    formats = FORMATS if library_config is None else {'.drawio'}
    library_root = cad_files.library(library_config)[0] if library_config is not None else None
    if suffix and suffix not in formats:
        raise ValueError('未知工具或参数')

    def check(relative, *, directory=False, write=False):
        path = checked(root, relative, directory=directory, formats=formats)
        if library_config is not None:
            library_path = '/'.join(path.relative_to(library_root).parts)
            cad_files.resolve_library(library_config, library_path,
                                      directory=directory, extensions=formats, write=write, missing=write)
        return path

    relative = args.get('path', '')
    if suffix is None:
        result = listing(root, relative, guard, check, formats)
    else:
        is_cad = suffix == '.sc'
        formats = {suffix}
        path = check(relative, write=not desc['annotations']['readOnlyHint'])
        def read_existing():
            with approved_directory(path.parent, guard) as parent:
                return cad_files.read(parent / path.name, verify_open=verify_handle(path))

        if desc['annotations']['readOnlyHint']:
            data, version = read_existing()
            result = dict(model=run_model(data)[1], version=version) if is_cad else dict(inspect_graph(data), version=version)
        else:
            expected = args['version']
            result = {}
            if is_cad:
                original, version = read_existing() if path.exists() else (None, 'new')
                if expected != version:
                    raise ValueError('文件版本冲突，请重新读取')
                data, result['model'] = run_model(original, args['commands'])
            else:
                if not isinstance(args['xml'], str):
                    raise ValueError('需要 Draw.io XML 文本')
                data = args['xml'].encode('utf-8')
                inspect_graph(data, summarize=False)

            @contextmanager
            def commit():
                with guard():
                    check(relative, write=True)
                    if parent.resolve(strict=True) != path.parent:
                        raise ValueError('保存目录已变化')
                    yield
            with approved_directory(path.parent, guard) as parent:
                result['version'], _ = cad_files.save_versioned(parent / path.name, data, expected,
                                                                commit_guard=commit, verify_open=verify_handle(path))
            return result
    with guard():
        return result
