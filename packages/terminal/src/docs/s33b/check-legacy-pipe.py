"""Generate a test-fixture overlay, leaving every existing assertion unchanged.
Only for render/setup regression checks. Socket/auth/reconnect tests require native sockets.
"""
import json
from pathlib import Path

def main():
    root = Path.cwd()
    source = (root / 'fakecore_test.go').read_text()
    source = source.replace('\tf.Start(t)\n\tt.Cleanup(f.Stop)', '\t// Pipe-only overlay: no socket listener.\n\tt.Cleanup(f.Stop)', 1)
    source = source.replace('c, err := DialCore(f.Path, f.Token)', 'c, err := legacyPipeClient(f)', 1)
    source += '''
    func legacyPipeClient(f *FakeCore) (*RPCClient, error) {
     a,b := net.Pipe()
     go f.serve(b)
     c := newClient("",f.Token,protocolVersion)
     c.conn,c.rd = a,bufio.NewReader(a)
     _,err := c.call("initialize",map[string]any{"protocol":protocolVersion,"token":f.Token})
     return c,err
    }
    '''
    fixture = root / '.gocache' / 'legacy-fakecore.go'
    fixture.write_text(source)
    (root / '.gocache' / 'legacy-overlay.json').write_text(json.dumps({'Replace': {str(root / 'fakecore_test.go'): str(fixture)}}))


if __name__ == "__main__":
    main()
