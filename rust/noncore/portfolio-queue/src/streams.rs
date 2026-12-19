//! Deterministic multi-project planning from a host-owned work inventory.
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

type Resources = BTreeMap<String, u64>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Limit {
    capacity: Resources,
    weight: u32,
    starts: u64,
    interval_ms: u64,
    next_ms: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Job {
    id: String,
    project: String,
    stream: String,
    pools: Vec<String>,
    needs: Vec<String>,
    demand: Resources,
    running: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    snapshot: String,
    now_ms: u64,
    limits: BTreeMap<String, Limit>,
    jobs: Vec<Job>,
    completed: Vec<String>,
}

#[derive(Serialize, Debug)]
pub struct Preview {
    pub snapshot: String,
    pub selected: Vec<String>,
    pub deferred: BTreeMap<String, String>,
    pub remaining: BTreeMap<String, Resources>,
    pub next_ms: Option<u64>,
    pub dispatch_authorized: bool,
}

fn valid(s: &str) -> bool {
    !s.is_empty() && s.len() <= 512 && s.bytes().all(|c| c.is_ascii_graphic() && c != b'/')
}

impl Job {
    fn scopes(&self) -> Vec<String> {
        let mut keys = vec![
            "global".into(),
            format!("project/{}", self.project),
            format!("stream/{}/{}", self.project, self.stream),
        ];
        keys.extend(self.pools.iter().map(|p| format!("pool/{p}")));
        keys
    }
}

fn unique(ids: &[String]) -> bool {
    ids.iter().all(|s| valid(s)) && ids.iter().collect::<BTreeSet<_>>().len() == ids.len()
}

fn fits(job: &Job, free: &BTreeMap<String, Resources>) -> Result<(), String> {
    for key in job.scopes() {
        for (unit, need) in &job.demand {
            match free.get(&key).and_then(|v| v.get(unit)) {
                None => return Err(format!("unknown:{key}:{unit}")),
                Some(n) if n < need => return Err(format!("capacity:{key}:{unit}")),
                _ => (),
            }
        }
    }
    Ok(())
}

fn charge(job: &Job, free: &mut BTreeMap<String, Resources>) {
    for key in job.scopes() {
        for (unit, need) in &job.demand {
            *free.get_mut(&key).unwrap().get_mut(unit).unwrap() -= need;
        }
    }
}

/// A start is charged only in this preview. The host records actual starts and
/// supplies running usage again on each event. Completion must be observed.
pub fn preview(mut req: Request) -> Result<Preview, &'static str> {
    if !valid(&req.snapshot)
        || req.jobs.len() > 4096
        || !unique(&req.completed)
        || !req.limits.contains_key("global")
        || req.limits.values().any(|x| x.weight == 0)
    {
        return Err("invalid inventory or limits");
    }
    let done: BTreeSet<_> = req.completed.iter().collect();
    let mut waiting = BTreeMap::new();
    let mut seen = BTreeSet::new();
    let mut out = Preview {
        snapshot: req.snapshot,
        selected: vec![],
        deferred: BTreeMap::new(),
        remaining: req
            .limits
            .iter()
            .map(|(k, v)| (k.clone(), v.capacity.clone()))
            .collect(),
        next_ms: None,
        dispatch_authorized: false,
    };
    for job in &req.jobs {
        if !valid(&job.id)
            || !valid(&job.project)
            || !valid(&job.stream)
            || !unique(&job.pools)
            || !unique(&job.needs)
            || !seen.insert(&job.id)
            || done.contains(&job.id)
            || job.demand.get("slots") != Some(&1)
            || job.demand.iter().any(|(k, v)| !valid(k) || *v == 0)
        {
            return Err("invalid job or duplicate identity");
        }
        if job.running {
            fits(job, &out.remaining).map_err(|_| "running usage exceeds or lacks limits")?;
            charge(job, &mut out.remaining);
        } else if let Some(id) = job.needs.iter().find(|id| !done.contains(id)) {
            out.deferred.insert(job.id.clone(), format!("needs:{id}"));
        } else {
            waiting.insert(&job.id, job);
        }
    }
    // Compare exact rational virtual finish times, first by project then stream.
    while !waiting.is_empty() {
        let mut ready = Vec::new();
        for job in waiting.values() {
            if let Err(reason) = fits(job, &out.remaining) {
                out.deferred.insert(job.id.clone(), reason);
                continue;
            }
            let keys = job.scopes();
            let due = keys.iter().map(|k| req.limits[k].next_ms).max().unwrap();
            if due > req.now_ms {
                out.deferred.insert(job.id.clone(), format!("rate:{due}"));
                continue;
            }
            ready.push((*job, keys));
        }
        let Some((job, keys)) = ready.into_iter().min_by(|(a, ak), (b, bk)| {
            for i in [1, 2] {
                let x = &req.limits[&ak[i]];
                let y = &req.limits[&bk[i]];
                let left = (x.starts as u128 + 1) * y.weight as u128;
                let right = (y.starts as u128 + 1) * x.weight as u128;
                if left != right {
                    return left.cmp(&right);
                }
            }
            a.id.cmp(&b.id)
        }) else {
            break;
        };
        charge(job, &mut out.remaining);
        for key in keys {
            let limit = req.limits.get_mut(&key).unwrap();
            limit.starts = limit.starts.checked_add(1).ok_or("start overflow")?;
            limit.next_ms = req
                .now_ms
                .checked_add(limit.interval_ms)
                .ok_or("time overflow")?;
        }
        waiting.remove(&job.id);
        out.selected.push(job.id.clone());
    }
    out.next_ms = out
        .deferred
        .values()
        .filter_map(|s| s.strip_prefix("rate:")?.parse().ok())
        .min();
    Ok(out)
}
