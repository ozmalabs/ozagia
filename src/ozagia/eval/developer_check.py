"""Expose the sandboxed developer suite to benchmark workers over MCP."""
from pathlib import Path
import sys

from ozagia.eval.fulfillment_build import developer_tests
from ozagia.integrations.mcp.server import serve

TOOL = 'run_tests'
ACTION = f'developer_{TOOL}'


class DeveloperCheck:
    def __init__(self, root):
        self.root = root

    def handle(self, request):
        if not isinstance(request, dict):
            return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
        if 'id' not in request:
            return None
        response = {'jsonrpc': '2.0', 'id': request['id']}
        method = request.get('method')
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'developer', 'version': '1'}}
        elif method == 'tools/list':
            result = {'tools': [{'name': TOOL, 'description': 'Run the developer unittest suite in the sandbox.',
                                 'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}}]}
        elif method == 'tools/call':
            params = request.get('params')
            if not isinstance(params, dict) or params.get('name') != TOOL or params.get('arguments', {}) != {}:
                return dict(response, error={'code': -32602, 'message': 'run_tests takes no arguments'})
            check = developer_tests(self.root, 20)
            result = {'content': [{'type': 'text', 'text': check['output']}], 'isError': check['is_error']}
        elif method == 'ping':
            result = {}
        else:
            return dict(response, error={'code': -32601, 'message': 'Unknown method'})
        return dict(response, result=result)


if __name__ == '__main__':
    sys.exit(serve(DeveloperCheck(Path(sys.argv[1]))))
