#pragma once
#include <array>
#include <atomic>
#include <mutex>
#include <cstring>
#include <cstdio>
#include <string>
#include <cstdint>

// Optional evidence only. No driver calls, allocations or pointer dereferences in the callback.
namespace xc3_fault {
using U = unsigned long long;
inline std::atomic<bool> enabled{false};
inline std::atomic<U> completed{0};
inline thread_local U retirement=0;
struct Retiring {
    U previous;
    explicit Retiring(U serial):previous(retirement){retirement=serial;}
    ~Retiring(){retirement=previous;}
};
struct Mapping {
    U handle{}, base{}, bytes{}, generation{}, retired_at{}, unbind_event{};
    unsigned type{}; U retire_serial{};
};
struct State {
    std::mutex lock;
    std::array<Mapping,32768> active{};
    std::array<Mapping,1024> retired{};
    U drops{}, unmatched{}, retire_count{};
    size_t start(U h) const { return ((h ^ (h >> 17)) * 11400714819323198485ull) >> 49; }
    void event(U seq,U h,U base,U bytes,unsigned type,bool bind) {
        std::lock_guard guard(lock);
        Mapping* free = nullptr;
        for (size_t j=0;j<64;++j) {
            auto& m=active[(start(h)+j)%active.size()];
            if (!m.generation) { if (!free) free=&m; continue; }
            if (m.handle!=h || m.type!=type || m.base!=base || m.bytes!=bytes) continue;
            if (!bind) {
                m.retire_serial=retirement; m.retired_at=completed.load(); m.unbind_event=seq;
                retired[retire_count++%retired.size()]=m; m={}; return;
            }
            // A duplicate event cannot establish the lifetime of an older mapping.
            ++drops; free=&m; break;
        }
        if (!bind) { ++unmatched; return; }
        if (free) *free={h,base,bytes,seq,0,0,type}; else ++drops;
    }
    U generation(U h) {
        for(size_t j=0;j<64;++j) {
            auto& m=active[(start(h)+j)%active.size()];
            if(m.handle==h && m.type==9 && m.generation) return m.generation;
        }
        return 0;
    }
    std::string overlaps(U lo,U hi) {
        std::lock_guard guard(lock);
        char line[320];
        std::snprintf(line,sizeof line,"; mapping gaps dropped=%llu unmatched=%llu completed=%llu",drops,unmatched,completed.load());
        std::string out=line;
        auto scan=[&](const auto& records) {
            unsigned hits=0;
            for(const auto& m:records) {
                if(!m.generation || !m.bytes || m.base>hi || (lo>=m.base && lo-m.base>=m.bytes)) continue;
                std::snprintf(line,sizeof line,"; %s type=%u handle=0x%llx base=0x%llx bytes=%llu bind=%llu unbind=%llu completedAtUnbind=%llu deferredSerial=%llu",
                    m.unbind_event?"retired":"live",m.type,m.handle,m.base,m.bytes,m.generation,m.unbind_event,m.retired_at,m.retire_serial);
                out+=line; if(++hits==12) break;
            }
        };
        scan(active); scan(retired); return out;
    }
};
inline State* state=nullptr;
inline State& init() { static State data; state=&data; return data; }
struct Slot { U handle,offset,range,gen,atDraw; unsigned binding,type; };
struct Draw {
    U serial,pipe,done,addr,size,ds;
    char vs[24],fs[24];
    unsigned count,instances,base,used,stream,format,offset,stride,divisor,safe,mask;
    int vertex;
    bool pushed,xfb,known;
    Slot slots[49];
};
struct Draws {
    std::mutex lock;
    std::array<Draw,64> ring{};
    U total{};
    std::string report() {
        std::lock_guard guard(lock);
        std::string out;
        char line[384];
        for(U i=total>ring.size()?total-ring.size():0;i<total;++i) {
            auto& d=ring[i%ring.size()];
            std::snprintf(line,sizeof line,"issue16 serial=%llu completed=%llu pipeline=0x%llx VS=%s FS=%s count=%u instances=%u baseInstance=%u baseVertex=%d xfb=%d pushed0=%d set0=0x%llx known=%d vsC3=0x%llx size=%llu\n",
                d.serial,d.done,d.pipe,d.vs,d.fs,d.count,d.instances,d.base,d.vertex,d.xfb,d.pushed,d.ds,d.known,d.addr,d.size);
            out+=line;
            std::snprintf(line,sizeof line,"  loc0 stream=%u format=%u offset=%u stride=%u divisor=%u safeMask=0x%x instanceMask=0x%x\n",
                d.stream,d.format,d.offset,d.stride,d.divisor,d.safe,d.mask);
            out+=line;
            for(unsigned j=0;j<d.used;++j) {
                auto& b=d.slots[j];
                std::snprintf(line,sizeof line,"  %s binding=%u type=%u buffer=0x%llx offset=%llu range=%llu bindGeneration=%llu drawGeneration=%llu\n",
                    b.type==100?"vertex":b.type==101?"index":"set0",b.binding,b.type,b.handle,b.offset,b.range,b.gen,b.atDraw);
                out+=line;
            }
        }
        return out;
    }
};
inline Draws& draws(){ static Draws data; return data; }
}
