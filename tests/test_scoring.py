from app.models.models import Contact

def test_contact_title_scoring():
    # 1. Test CEO score
    c1 = Contact(first_name="Alice", last_name="Smith", job_title="CEO & Founder", company_domain="test.com")
    assert c1.priority_score == 100
    
    # 2. Test CTO score
    c2 = Contact(first_name="Bob", last_name="Jones", job_title="Chief Technology Officer", company_domain="test.com")
    assert c2.priority_score == 95

    # 3. Test Co-Founder score
    c3 = Contact(first_name="Charlie", last_name="Brown", job_title="Co-Founder", company_domain="test.com")
    assert c3.priority_score == 90

    # 4. Test VP Engineering score
    c4 = Contact(first_name="David", last_name="Green", job_title="VP of Engineering", company_domain="test.com")
    assert c4.priority_score == 85

    # 5. Test Head of Product score
    c5 = Contact(first_name="Eve", last_name="White", job_title="Head of Product", company_domain="test.com")
    assert c5.priority_score == 80

    # 6. Test generic employee score
    c6 = Contact(first_name="Frank", last_name="Black", job_title="Software Engineer", company_domain="test.com")
    assert c6.priority_score == 50


def test_contact_sorting():
    contacts = [
        Contact(first_name="Frank", last_name="Black", job_title="Software Engineer", company_domain="test.com"),
        Contact(first_name="Alice", last_name="Smith", job_title="CEO", company_domain="test.com"),
        Contact(first_name="Bob", last_name="Jones", job_title="CTO", company_domain="test.com"),
        Contact(first_name="Eve", last_name="White", job_title="Head of Product", company_domain="test.com")
    ]
    
    # Sort contacts descending by score
    contacts.sort(key=lambda x: x.priority_score, reverse=True)
    
    assert contacts[0].first_name == "Alice"  # CEO (100)
    assert contacts[1].first_name == "Bob"    # CTO (95)
    assert contacts[2].first_name == "Eve"    # Head of Product (80)
    assert contacts[3].first_name == "Frank"  # Engineer (50)
