use adblock::{
    Engine,
    lists::{FilterSet, ParseOptions},
    request::Request,
    resources::{InMemoryResourceStorage, PermissionMask, Resource},
};
use pyo3::{exceptions::PyValueError, prelude::*};

#[pyclass(unsendable)]
struct Blocker(Engine);

#[pymethods]
impl Blocker {
    #[new]
    fn new(lists: Vec<(String, bool)>, resources: &str) -> PyResult<Self> {
        let mut filters = FilterSet::new(false);
        for (text, trusted) in lists {
            filters.add_filter_list(
                text,
                ParseOptions {
                    permissions: PermissionMask::from_bits(u8::from(trusted)),
                    ..Default::default()
                },
            );
        }
        let mut engine = Engine::new_with_filter_set(filters);
        let mut storage = InMemoryResourceStorage::default();
        for resource in serde_json::from_str::<Vec<Resource>>(resources)
            .map_err(|e| PyValueError::new_err(e.to_string()))?
        {
            storage
                .add_resource(resource)
                .map_err(|e| PyValueError::new_err(format!("{e:?}")))?;
        }
        engine.use_resource_storage(storage);
        Ok(Self(engine))
    }

    fn blocked(&self, url: &str, source: &str, kind: &str, method: &str) -> bool {
        Request::new(url, source, kind, method)
            .is_ok_and(|r| self.0.check_network_request(&r).should_block())
    }

    fn page(&self, url: &str, classes: Vec<String>, ids: Vec<String>) -> (Vec<String>, String) {
        let mut page = self.0.url_cosmetic_resources(url);
        if !page.generichide {
            page.hide_selectors.extend(self.0.hidden_class_id_selectors(
                classes,
                ids,
                &page.exceptions,
            ));
        }
        (
            page.hide_selectors.into_iter().collect(),
            page.injected_script,
        )
    }
}

#[pymodule]
fn _filter(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Blocker>()
}
