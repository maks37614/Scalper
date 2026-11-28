"""Bounded idle work; admission always rechecks the authoritative ledger."""
import json
import os


class SnapshotCache:
    def __init__(self):
        self.signature=None
        self.data=None

    @staticmethod
    def stamp(st):
        return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns

    def read(self,path):
        try:
            with path.open('rb') as fh:
                signature=self.stamp(os.fstat(fh.fileno()))
                if signature[2]>65536:raise ValueError('oversize')
                if signature==self.signature:return self.data
                raw=fh.read(65537)
                if len(raw)>65536:raise ValueError('oversize')
                if signature!=self.stamp(os.fstat(fh.fileno())):raise ValueError('snapshot changed during read')
                data=json.loads(raw)
                self.signature,self.data=signature,data
                return data
        except (OSError,ValueError,TypeError):
            self.signature=self.data=None
            raise


class IdleGate:
    def __init__(self):
        self.checked=None
        self.reason=None

    def get(self,ledger,now,mono,has_valid,busy):
        if busy:
            self.checked=None
            return 'session_busy'
        if has_valid or self.checked is None or not 0<=mono-self.checked<1:
            self.reason=ledger.block_reason(now)
            self.checked=mono
        return self.reason
