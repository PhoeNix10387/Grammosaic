CREATE TABLE aliases(alias TEXT PRIMARY KEY, work_id TEXT NOT NULL REFERENCES works, payload TEXT NOT NULL);
CREATE TABLE canonical_parent_summaries (
                id TEXT PRIMARY KEY,
                parent_id TEXT NOT NULL,
                content_sha256 TEXT NOT NULL,
                model_name TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                resource_identity TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL,
                reading_notes TEXT NOT NULL,
                UNIQUE(parent_id, content_sha256, model_name, prompt_version)
            );
CREATE TABLE collection_members(collection_id TEXT NOT NULL REFERENCES collections,
 source_json TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(collection_id,source_json));
CREATE TABLE collections(id TEXT PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE curation_batches (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE document_parsing_plans (document_id TEXT PRIMARY KEY REFERENCES documents(document_id), batch_id TEXT NOT NULL REFERENCES curation_batches, file_sha256 TEXT NOT NULL, eligibility TEXT NOT NULL CHECK(eligibility IN ('eligible','hold')), recommended_tier TEXT NOT NULL CHECK(recommended_tier IN ('standard','advanced')), payload TEXT NOT NULL, selection_status TEXT NOT NULL DEFAULT 'active' CHECK(selection_status IN ('active','suppressed')));
CREATE TABLE document_state(document_id TEXT PRIMARY KEY REFERENCES documents(document_id),
 file_available INTEGER NOT NULL, parse_status TEXT NOT NULL, search_allowed INTEGER NOT NULL,
 hybrid_indexed INTEGER NOT NULL, active_representation TEXT, reading_status TEXT NOT NULL);
CREATE TABLE documents (
                sha256 TEXT PRIMARY KEY,
                document_id TEXT NOT NULL UNIQUE,
                work_id TEXT NOT NULL,
                canonical_document_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'indexed', 'suppressed', 'pending_parse', 'pending_ocr', 'failed'
                )),
                title TEXT NOT NULL,
                authors TEXT NOT NULL,
                year INTEGER,
                doi TEXT,
                venue TEXT,
                document_type TEXT NOT NULL,
                page_count INTEGER,
                source_path TEXT NOT NULL,
                parsed_path TEXT,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
CREATE TABLE identity_candidates(left_work TEXT NOT NULL,right_work TEXT NOT NULL,reason TEXT NOT NULL,
 PRIMARY KEY(left_work,right_work));
CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
CREATE TABLE metadata_batches (batch_id TEXT PRIMARY KEY, proposal_hash TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, applied_at TEXT NOT NULL, rolled_back_at TEXT, snapshots TEXT NOT NULL);
CREATE TABLE metadata_changes (batch_id TEXT NOT NULL REFERENCES metadata_batches, work_id TEXT NOT NULL REFERENCES works, field TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, evidence_json TEXT NOT NULL, PRIMARY KEY(batch_id,work_id,field));
CREATE TABLE metadata_review (work_id TEXT PRIMARY KEY REFERENCES works, status TEXT NOT NULL, issues_json TEXT NOT NULL, evidence_json TEXT NOT NULL, batch_id TEXT NOT NULL REFERENCES metadata_batches, checked_at TEXT NOT NULL);
CREATE TABLE public_bindings(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
CREATE TABLE representations(id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(document_id),
 file_sha256 TEXT NOT NULL, parser TEXT NOT NULL, path TEXT NOT NULL, status TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE source_passages(id TEXT PRIMARY KEY, original_id TEXT NOT NULL,
 representation_id TEXT NOT NULL REFERENCES representations, document_id TEXT NOT NULL,
 work_id TEXT NOT NULL, payload TEXT NOT NULL, text_sha256 TEXT NOT NULL);
CREATE TABLE summary_links(summary_id TEXT PRIMARY KEY REFERENCES canonical_parent_summaries(id),
 passage_id TEXT, status TEXT NOT NULL);
CREATE TABLE topics(id TEXT PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE version_selection_batches (id TEXT PRIMARY KEY, payload TEXT NOT NULL, archive TEXT NOT NULL);
CREATE TABLE work_classification_categories (work_id TEXT NOT NULL REFERENCES work_classifications ON DELETE CASCADE, category TEXT NOT NULL, PRIMARY KEY(work_id,category));
CREATE TABLE work_classifications (work_id TEXT PRIMARY KEY REFERENCES works, batch_id TEXT NOT NULL REFERENCES curation_batches, priority TEXT NOT NULL CHECK(priority IN ('P1','P2','P3','U')), record TEXT NOT NULL);
CREATE TABLE work_selections (work_id TEXT PRIMARY KEY REFERENCES works, canonical_work_id TEXT NOT NULL REFERENCES works(work_id), selected_document_id TEXT UNIQUE REFERENCES documents(document_id), status TEXT NOT NULL CHECK(status IN ('active','suppressed','bibliographic_only')), batch_id TEXT NOT NULL REFERENCES version_selection_batches(id));
CREATE TABLE work_topics(work_id TEXT NOT NULL REFERENCES works,topic_id TEXT NOT NULL REFERENCES topics,
 PRIMARY KEY(work_id,topic_id));
CREATE TABLE works(work_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE INDEX classification_category ON work_classification_categories(category,work_id);
CREATE INDEX classification_priority ON work_classifications(priority,work_id);
CREATE INDEX documents_doi ON documents(doi);
CREATE INDEX documents_title ON documents(title);
CREATE INDEX documents_work_id ON documents(work_id);
CREATE INDEX source_document ON source_passages(document_id);
CREATE INDEX source_original ON source_passages(original_id);
INSERT INTO metadata VALUES ('schema_version','7');
